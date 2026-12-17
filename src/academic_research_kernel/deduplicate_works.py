"""候选文献去重：DOI 归一优先，标题归一为候选关系兜底。纯离线、确定性，无网络访问。

LA-01: 无 DOI 的文献不得仅凭标题直接判重移除。同标题条目先比对作者与年份：
作者交集非空且年份一致（或任一方缺年份）才判重复；否则双方都保留，并记入
title_candidates 供人工核对。
"""
from __future__ import annotations

import argparse
import json
import re
import sys



def normalize_doi(doi) -> str:
    return (doi or '').strip().lower().removeprefix('https://doi.org/').removeprefix(
        'http://doi.org/').removeprefix('https://dx.doi.org/').removeprefix('doi:')


def normalize_title(title) -> str:
    """小写、去标点、折叠空白;保留 Unicode 字母数字 (AV-03)。"""
    return ' '.join(re.findall(r'[^\W_]+', (title or '').lower()))


def work_key(work: dict):
    """DOI 存在用 doi: 键，否则用 title: 键；两者皆无返回 None（保留并计数，不猜）。"""
    doi = normalize_doi(work.get('doi'))
    if doi:
        return 'doi:' + doi
    title = normalize_title(work.get('title'))
    return 'title:' + title if title else None


def _norm_authors(work) -> set:
    """作者名归一集合（个人姓名或机构名统一小写去标点）。"""
    names = set()
    for author in work.get('authors') or []:
        if isinstance(author, dict):
            raw = ' '.join(str(author.get(k) or '') for k in ('family', 'given', 'name'))
        else:
            raw = str(author)
        norm = ' '.join(re.findall(r'[a-z0-9]+|[一-鿿]', raw.lower()))
        if norm:
            names.add(norm)
    return names


def _year(work):
    return str(work.get('year') or work.get('publication_year') or '').strip()


class _TitleGroup:
    def __init__(self, first):
        self.titles = []
        self.first_author = {}
        self.first_author_year = {}
        self.add(first, _norm_authors(first), _year(first))

    def add(self, work, authors, year):
        pos = len(self.titles)
        self.titles.append(work.get('title'))
        for author in authors:
            self.first_author.setdefault(author, pos)
            self.first_author_year.setdefault((author, year), pos)

    def match(self, authors, year):
        # Only kept rows are indexed. Minimum position reproduces first-hit order,
        # even when different authors or exact and missing years match different rows.
        end = best = len(self.titles)
        for author in authors:
            if year:
                best = min(best, self.first_author_year.get((author, year), end),
                           self.first_author_year.get((author, ''), end))
            else:
                best = min(best, self.first_author.get(author, end))
        return best if best < end else None


def deduplicate_works(works: list) -> dict:
    """保留首见条目；DOI 确定的重复记入 removed；无 DOI 同标题仅在同作者同年份
    证据下判重，其余降级为 title_candidates 候选关系（双方保留）。"""
    kept, removed, candidates = [], [], []
    seen = {}
    title_index = {}
    unidentified = 0
    for work in works:
        doi = normalize_doi(work.get('doi'))
        if doi:
            key = 'doi:' + doi
            if key in seen:
                removed.append({
                    'work': work,
                    'key': key,
                    'reason': 'same-doi',
                    'duplicate_of': seen[key].get('title'),
                })
            else:
                seen[key] = work
                kept.append(work)
            continue
        title = normalize_title(work.get('title'))
        if not title:
            unidentified += 1
            kept.append(work)
            continue
        group = title_index.get(title)
        if group is None:
            title_index[title] = work  # No author/year evidence needed until a collision.
            kept.append(work)
            continue
        if not isinstance(group, _TitleGroup):
            title_index[title] = group = _TitleGroup(group)
        authors, year = _norm_authors(work), _year(work)
        duplicate = group.match(authors, year)
        if duplicate is not None:
            removed.append({
                'work': work,
                'key': 'title:' + title,
                'reason': 'same-title',
                'duplicate_of': group.titles[duplicate],
            })
        else:
            group.add(work, authors, year)
            candidates.append({
                'title': title,
                'note': '同标题但作者/年份证据不一致，双方均保留，待人工核对',
                'works': group.titles.copy(),  # Each public candidate owns its full prefix.
            })
            kept.append(work)
    return {
        'kept': kept,
        'removed': removed,
        'title_candidates': candidates,
        'summary': {
            'input': len(works),
            'kept': len(kept),
            'removed': len(removed),
            'unidentifiable_kept': unidentified,
            'title_candidates': len(candidates),
        },
    }


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
