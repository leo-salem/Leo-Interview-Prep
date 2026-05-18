"""Audit the question DB for likely duplicates.

Reports:
1. **Exact normalized matches** - same title hash, different IDs.
2. **Fuzzy clusters** - questions linked by trigram similarity >= threshold,
   transitively grouped via union-find so each "cluster" reads as a single
   suspect group instead of N(N-1)/2 pairs.
3. **Cross-topic warnings** - when a fuzzy cluster spans more than one
   topic/section. Same-topic dupes are often genuine variants; cross-topic
   dupes are almost always real duplication that should be merged.

Read-only. Prints a summary; doesn't merge or delete anything.

Run:
    docker compose exec api python -m scripts.check_duplicates
    docker compose exec api python -m scripts.check_duplicates --threshold 0.8
    docker compose exec api python -m scripts.check_duplicates --threshold 0.65 --cross-topic-only
"""
from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict

from sqlalchemy import func, select

from app.db.models import Question, Section, Topic
from app.db.session import session_scope
from app.logging_setup import configure_logging, get_logger
from app.services.dedup import normalize_title

log = get_logger(__name__)


class UnionFind:
    """Simple union-find with path compression and union by rank."""

    def __init__(self, ids: list[int]) -> None:
        self.parent = {i: i for i in ids}
        self.rank = {i: 0 for i in ids}

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1
        return True

    def clusters(self) -> dict[int, list[int]]:
        out: dict[int, list[int]] = defaultdict(list)
        for x in self.parent:
            out[self.find(x)].append(x)
        return out


async def main(threshold: float, cross_topic_only: bool) -> None:
    configure_logging()
    async with session_scope() as session:
        # Fetch every question once with its topic + section context.
        stmt = (
            select(Question, Topic, Section)
            .join(Topic, Topic.id == Question.topic_id)
            .join(Section, Section.id == Topic.section_id)
        )
        rows = (await session.execute(stmt)).all()
        meta: dict[int, tuple[Question, Topic, Section]] = {
            q.id: (q, t, s) for (q, t, s) in rows
        }
        all_ids = list(meta.keys())

        # ---- Phase 1: exact normalized matches ----
        by_hash: dict[str, list[int]] = defaultdict(list)
        for qid, (q, _t, _s) in meta.items():
            if q.title_hash:
                by_hash[q.title_hash].append(qid)
        exact_groups = {h: ids for h, ids in by_hash.items() if len(ids) > 1}

        print()
        print(
            f"=== EXACT normalized-title duplicates: "
            f"{len(exact_groups)} group(s) ==="
        )
        for h, ids in exact_groups.items():
            sample_q = meta[ids[0]][0]
            norm = normalize_title(sample_q.title)
            print(f"  normalized: '{norm}' (hash {h[:10]})")
            for qid in ids:
                q, t, s = meta[qid]
                print(
                    f"    [{qid}] {s.slug}/{t.slug}/{q.slug}  ->  {q.title}"
                )
            print()

        # ---- Phase 2: fuzzy similarity edges + union-find clustering ----
        # For each question, fetch its near-neighbors above threshold via
        # the pg_trgm index, then union them.
        uf = UnionFind(all_ids)
        edges: list[tuple[int, int, float]] = []

        for qid in all_ids:
            q, _t, _s = meta[qid]
            if not q.title:
                continue
            probe = normalize_title(q.title)
            sim_expr = func.similarity(Question.title_normalized, probe)
            probe_stmt = (
                select(Question.id, sim_expr.label("sim"))
                .where(
                    Question.id != qid,
                    sim_expr >= threshold,
                )
                .order_by(sim_expr.desc())
                .limit(10)
            )
            for nid, sim in (await session.execute(probe_stmt)).all():
                if nid in meta:
                    uf.union(qid, nid)
                    a, b = (qid, nid) if qid < nid else (nid, qid)
                    edges.append((a, b, float(sim)))

        clusters = {
            root: ids for root, ids in uf.clusters().items() if len(ids) > 1
        }

        # De-dup edges and group by cluster root for readable output.
        edge_set: dict[tuple[int, int], float] = {}
        for a, b, sim in edges:
            edge_set[(a, b)] = max(edge_set.get((a, b), 0.0), sim)

        cluster_edges: dict[int, list[tuple[int, int, float]]] = defaultdict(
            list
        )
        for (a, b), sim in edge_set.items():
            cluster_edges[uf.find(a)].append((a, b, sim))

        same_topic_clusters: list[tuple[int, list[int]]] = []
        cross_topic_clusters: list[tuple[int, list[int]]] = []
        for root, ids in clusters.items():
            topics = {meta[i][1].id for i in ids}
            if len(topics) > 1:
                cross_topic_clusters.append((root, ids))
            else:
                same_topic_clusters.append((root, ids))

        if not cross_topic_only:
            print(
                f"=== FUZZY clusters (sim >= {threshold}, "
                f"same-topic): {len(same_topic_clusters)} ==="
            )
            for root, ids in same_topic_clusters:
                _print_cluster(root, ids, meta, cluster_edges[root])

        print(
            f"=== FUZZY clusters (sim >= {threshold}, "
            f"CROSS-TOPIC): {len(cross_topic_clusters)} ==="
        )
        if cross_topic_clusters:
            print("  (these are the highest-priority duplicates to merge)")
            print()
        for root, ids in cross_topic_clusters:
            _print_cluster(root, ids, meta, cluster_edges[root])

        print()
        print(
            f"=== summary: {len(exact_groups)} exact group(s), "
            f"{len(same_topic_clusters)} same-topic cluster(s), "
            f"{len(cross_topic_clusters)} CROSS-TOPIC cluster(s) ==="
        )


def _print_cluster(
    root: int,
    ids: list[int],
    meta: dict[int, tuple[Question, Topic, Section]],
    edges: list[tuple[int, int, float]],
) -> None:
    topics = {meta[i][1].slug for i in ids}
    sections = {meta[i][2].slug for i in ids}
    badge = "CROSS-TOPIC" if len(topics) > 1 else "same-topic"
    if len(sections) > 1:
        badge = "CROSS-SECTION"
    print(
        f"  cluster #{root} ({len(ids)} questions, {badge}): "
        f"sections={sorted(sections)} topics={sorted(topics)}"
    )
    for qid in sorted(ids):
        q, t, s = meta[qid]
        print(f"    [{qid}] {s.slug}/{t.slug}/{q.slug}  ->  {q.title}")
    edges_sorted = sorted(edges, key=lambda e: -e[2])[:5]
    if edges_sorted:
        print("    top similarity edges:")
        for a, b, sim in edges_sorted:
            print(f"      {sim:.2f}  [{a}] <-> [{b}]")
    print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.7,
        help="trigram similarity threshold (0..1)",
    )
    parser.add_argument(
        "--cross-topic-only",
        action="store_true",
        help="only print cross-topic clusters (skip same-topic noise)",
    )
    args = parser.parse_args()
    asyncio.run(main(args.threshold, args.cross_topic_only))
