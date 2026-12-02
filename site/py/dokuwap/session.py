"""Holds a loaded drawing, current settings and derived topology/faces."""
from __future__ import annotations

import os
from typing import Optional

from .drawing import Drawing, load_drawing
from .export import orient, profile_path, write_profile
from .profile import Faces, chain_report
from .topology import Settings, Topology, build_topology


class Session:
    def __init__(self, dxf_path: str, source_path: Optional[str] = None,
                 out_dir: Optional[str] = None):
        self.drawing: Drawing = load_drawing(dxf_path, source_path)
        self.out_dir = out_dir          # None: write next to the source drawing
        axis = self.drawing.axis_candidates[0].y if self.drawing.axis_candidates else None
        self.settings = Settings(axis_y=axis)
        self.rebuild()

    def rebuild(self) -> None:
        self.topo: Topology = build_topology(self.drawing, self.settings)
        self.faces = Faces(self.topo)

    # ------------------------------------------------------------ picking
    def candidates_at(self, p) -> list[dict]:
        return self._expand(self.faces.at_point(p))

    def candidates_of_edge(self, sid: int) -> list[dict]:
        return self._expand(self.faces.of_edge(sid))

    def _expand(self, face_ids: list[int]) -> list[dict]:
        """For every face offer the merged region first, then the bare face."""
        out: list[dict] = []
        seen: set[tuple[int, ...]] = set()
        for f in face_ids:
            region = self.faces.region(f)
            groups = []
            sl = self.faces.slivers(region)
            if sl:
                groups.append((sorted(region + sl), "with thin sliver(s)"))
            groups.append((region, "merged region" if len(region) > 1 else "single region"))
            if len(region) > 1:
                groups.append(([f], "single face only"))
            for group, label in groups:
                key = tuple(group)
                if key in seen:
                    continue
                seen.add(key)
                info = self.region_info(group)
                info["label"] = label
                out.append(info)
        return out

    def region_info(self, faces: list[int]) -> dict:
        area = sum(self.faces.faces[f].area for f in faces)
        edges = self.faces.boundary(faces)
        return {"faces": faces, "area": round(area, 3), "edges": edges,
                "small": all(self.faces.is_small(self.faces.faces[f]) for f in faces),
                "slivers": [f for f in faces if self.faces.is_sliver(f)]}

    def union(self, face_ids: list[int]) -> list[int]:
        return self.faces.boundary(face_ids)

    def report(self, sids: list[int]) -> dict:
        return chain_report(self.topo, sids)

    # ------------------------------------------------------------ export
    def oriented(self, sids: list[int], flip: bool = False) -> dict:
        return orient(self.topo, sids, self.settings.axis_y, flip)

    @property
    def output_path(self) -> str:
        p = profile_path(self.drawing.source_path)
        return os.path.join(self.out_dir, os.path.basename(p)) if self.out_dir else p

    def save(self, sids: list[int], flip: bool = False, path: Optional[str] = None) -> str:
        res = self.oriented(sids, flip)
        out = path or self.output_path
        ver = getattr(self.drawing.doc, "dxfversion", "AC1027")
        if ver < "AC1024":
            ver = "AC1027"
        return write_profile(res["segs"], out, self.drawing.insunits, ver)

    def output_exists(self) -> bool:
        return os.path.exists(self.output_path)
