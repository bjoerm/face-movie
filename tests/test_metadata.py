"""Unit tests for digiKam XMP/sidecar parsing, EXIF orientation, dates, and person matching."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from face_movie.check_images.check_images import check_and_process_images
from face_movie.check_images.landmarks import FaceLandmarksResult
from face_movie.pydantic_models.pydantic_models import FaceMovieConfig, ImageRaw, PersonConfig
from face_movie.read_images.metadata import (
    collect_face_regions,
    extract_creation_date,
    map_region_to_upright_pixels,
    normalize_person_name,
    parse_xmp_regions,
    transform_normalized_box,
)

SAMPLE_MWG_XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/"
    xmlns:stDim="http://ns.adobe.com/xap/1.0/sType/Dimensions#"
    xmlns:stArea="http://ns.adobe.com/xmp/sType/Area#">
   <mwg-rs:Regions rdf:parseType="Resource">
    <mwg-rs:AppliedToDimensions stDim:w="1000" stDim:h="500" stDim:unit="pixel"/>
    <mwg-rs:RegionList>
     <rdf:Bag>
      <rdf:li>
       <rdf:Description mwg-rs:Name="Max Mustermann" mwg-rs:Type="Face">
        <mwg-rs:Area stArea:x="0.5" stArea:y="0.5" stArea:w="0.2" stArea:h="0.4" stArea:unit="normalized"/>
       </rdf:Description>
      </rdf:li>
     </rdf:Bag>
    </mwg-rs:RegionList>
   </mwg-rs:Regions>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>"""

SAMPLE_MP_XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:MP="http://ns.microsoft.com/photo/1.2/"
    xmlns:MPRI="http://ns.microsoft.com/photo/1.2/t/RegionInfo#"
    xmlns:MPReg="http://ns.microsoft.com/photo/1.2/t/Region#">
   <MP:RegionInfo rdf:parseType="Resource">
    <MPRI:Regions>
     <rdf:Bag>
      <rdf:li MPReg:PersonDisplayName="Erika Musterfrau" MPReg:Rectangle="0.1, 0.2, 0.3, 0.4"/>
     </rdf:Bag>
    </MPRI:Regions>
   </MP:RegionInfo>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>"""


class _StubDetector:
    def detect_in_region(self, image_rgb, face_region, pad_ratio=0.35):
        fx, fy, fw, fh = face_region
        return FaceLandmarksResult(
            left_eye=(fx + fw * 0.35, fy + fh * 0.4),
            right_eye=(fx + fw * 0.65, fy + fh * 0.4),
            nose_tip=(fx + fw * 0.5, fy + fh * 0.6),
            mouth_left=(fx + fw * 0.4, fy + fh * 0.8),
            mouth_right=(fx + fw * 0.6, fy + fh * 0.8),
            mouth_center=(fx + fw * 0.5, fy + fh * 0.8),
            inter_ocular_px=fw * 0.3,
            roll_deg=0.0,
            yaw_ratio=0.0,
            inside_region_ratio=1.0,
        )


def _make_jpeg_bytes(size=(800, 600), xmp_xml: str | None = None, exif_orientation: int | None = None, dto: str | None = None) -> bytes:
    img = Image.new("RGB", size, color=(120, 140, 160))
    exif = Image.Exif()
    if exif_orientation is not None:
        exif[274] = exif_orientation
    if dto is not None:
        exif[306] = dto
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    raw = buf.getvalue()
    if xmp_xml:
        # Inject XMP APP1 segment right after SOI (FF D8)
        xmp_payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp_xml.encode("utf-8")
        seg_len = len(xmp_payload) + 2
        app1 = b"\xff\xe1" + seg_len.to_bytes(2, "big") + xmp_payload
        raw = raw[:2] + app1 + raw[2:]
    return raw


def test_parse_mwg_and_mp_regions():
    mwg = parse_xmp_regions(SAMPLE_MWG_XMP, source_kind="embedded")
    assert len(mwg) == 1
    assert mwg[0].person_name == "Max Mustermann"
    assert abs(mwg[0].x_norm - 0.4) < 1e-6
    assert abs(mwg[0].y_norm - 0.3) < 1e-6
    assert abs(mwg[0].w_norm - 0.2) < 1e-6
    assert abs(mwg[0].h_norm - 0.4) < 1e-6

    mp = parse_xmp_regions(SAMPLE_MP_XMP, source_kind="sidecar")
    assert len(mp) == 1
    assert mp[0].person_name == "Erika Musterfrau"
    assert abs(mp[0].x_norm - 0.1) < 1e-6
    assert abs(mp[0].y_norm - 0.2) < 1e-6


def test_sidecar_priority_over_embedded(tmp_path: Path):
    img_path = tmp_path / "photo.jpg"
    img_bytes = _make_jpeg_bytes(xmp_xml=SAMPLE_MWG_XMP)
    img_path.write_bytes(img_bytes)
    sidecar_path = tmp_path / "photo.jpg.xmp"
    sidecar_path.write_text(SAMPLE_MP_XMP, encoding="utf-8")

    regions = collect_face_regions(img_path, img_bytes, read_embedded_xmp=True, read_xmp_sidecars=True)
    assert len(regions) == 1
    assert regions[0].person_name == "Erika Musterfrau"
    assert regions[0].source_kind == "sidecar"

    regions_no_sidecar = collect_face_regions(img_path, img_bytes, read_embedded_xmp=True, read_xmp_sidecars=False)
    assert len(regions_no_sidecar) == 1
    assert regions_no_sidecar[0].person_name == "Max Mustermann"
    assert regions_no_sidecar[0].source_kind == "embedded"


def test_person_matching_exact_and_ambiguous(tmp_path: Path):
    assert normalize_person_name("  Max   Mustermann ") == "max mustermann"
    assert normalize_person_name("Max") != normalize_person_name("Max Mustermann")

    dup_xmp = SAMPLE_MWG_XMP.replace(
        "</rdf:Bag>",
        """<rdf:li>
       <rdf:Description mwg-rs:Name="  max   mustermann " mwg-rs:Type="Face">
        <mwg-rs:Area stArea:x="0.2" stArea:y="0.5" stArea:w="0.1" stArea:h="0.2" stArea:unit="normalized"/>
       </rdf:Description>
      </rdf:li></rdf:Bag>""",
    )
    img_bytes = _make_jpeg_bytes(size=(1000, 500), xmp_xml=dup_xmp)
    img_path = tmp_path / "dup.jpg"
    img_path.write_bytes(img_bytes)

    cfg = FaceMovieConfig(person=PersonConfig(name="Max Mustermann"))
    res = check_and_process_images([ImageRaw(path=img_path, image=img_bytes)], cfg, landmark_detector=_StubDetector())
    assert len(res.accepted) == 0
    assert res.excluded[0].reason_code == "ambiguous_person_region"


def test_invalid_coordinates_excluded(tmp_path: Path):
    bad_xmp = SAMPLE_MWG_XMP.replace('stArea:x="0.5"', 'stArea:x="2.5"')
    img_bytes = _make_jpeg_bytes(size=(1000, 500), xmp_xml=bad_xmp)
    img_path = tmp_path / "bad.jpg"
    cfg = FaceMovieConfig(person=PersonConfig(name="Max Mustermann"))
    res = check_and_process_images([ImageRaw(path=img_path, image=img_bytes)], cfg, landmark_detector=_StubDetector())
    assert len(res.accepted) == 0
    assert res.excluded[0].reason_code == "invalid_region"


def test_exif_orientation_box_transform():
    # Box in raw landscape (1000x500): left-top corner (0.1, 0.2, 0.2, 0.4)
    # With orientation=6 (rotate 90 CW -> 500x1000), (x, y, w, h) -> (1 - y - h, x, h, w) = (0.4, 0.1, 0.4, 0.2)
    tx, ty, tw, th = transform_normalized_box(0.1, 0.2, 0.2, 0.4, exif_orientation=6)
    assert abs(tx - 0.4) < 1e-6
    assert abs(ty - 0.1) < 1e-6
    assert abs(tw - 0.4) < 1e-6
    assert abs(th - 0.2) < 1e-6

    regions = parse_xmp_regions(SAMPLE_MWG_XMP, source_kind="embedded")
    px_box = map_region_to_upright_pixels(regions[0], raw_size=(1000, 500), upright_size=(500, 1000), exif_orientation=6)
    assert px_box is not None
    # Center (0.5, 0.5) stays centered at (250, 500); 0.2*1000=200px, 0.4*500=200px -> (150, 400, 200, 200)
    assert px_box == (150, 400, 200, 200)


def test_creation_date_extraction_and_missing():
    img_with_date = Image.open(io.BytesIO(_make_jpeg_bytes(dto="2020:05:17 09:30:00")))
    dt, src = extract_creation_date(img_with_date)
    assert dt is not None and dt.year == 2020 and dt.month == 5
    assert src == "exif:DateTime"

    img_no_date = Image.open(io.BytesIO(_make_jpeg_bytes()))
    dt2, src2 = extract_creation_date(img_no_date)
    assert dt2 is None
    assert src2 == "filename_fallback"
