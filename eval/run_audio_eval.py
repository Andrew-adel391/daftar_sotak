#!/usr/bin/env python3
"""Egyptian Arabic extraction evaluation harness for Daftar Sotak (دفتر بصوتك).

IMPORTANT METRIC SEPARATION:
  - Offline text cases (`--offline`) validate schema parsing, never-guess sanitization,
    zero-vs-null handling, house alias matching, and clinical safety scrubbing ONLY.
    They are NEVER reported as audio accuracy.
  - Real audio cases (`--audio-manifest <path>`) send actual audio recordings
    (.wav, .mp3, .m4a, .ogg, .opus, .webm, .aac, .flac) to Gemini and report true
    Real Audio Accuracy (case-level and field-level) in a dedicated section.
"""

import argparse
import importlib.util
import json
import mimetypes
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
CANDIDATE_VOICE_PATHS = [
    REPO_ROOT / "addons" / "daftar_sotak" / "services" / "voice_extractor.py",
    Path("/mnt/extra-addons/daftar_sotak/services/voice_extractor.py"),
]

VOICE_MODULE_PATH = next((p for p in CANDIDATE_VOICE_PATHS if p.is_file()), CANDIDATE_VOICE_PATHS[0])

spec = importlib.util.spec_from_file_location("voice_extractor", VOICE_MODULE_PATH)
assert spec and spec.loader, f"Could not load voice_extractor from {VOICE_MODULE_PATH}"
voice_extractor = importlib.util.module_from_spec(spec)
sys.modules["voice_extractor"] = voice_extractor
spec.loader.exec_module(voice_extractor)

DEFAULT_HOUSES = [
    {"id": 1, "name": "عنبر 1 (البحري)", "code": "H1", "spoken_aliases": "عنبر واحد, العنبر البحري, الأول"},
    {"id": 2, "name": "عنبر 2 (القبلي)", "code": "H2", "spoken_aliases": "عنبر اتنين, العنبر القبلي, التاني"},
]

AUDIO_MIME_BY_EXT = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".webm": "audio/webm",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
}

CORE_EVAL_FIELDS = ("mortality", "feed_qty", "feed_unit", "water_liters", "temperature_c")


def _guess_mime_type(audio_path: Path, explicit_mime: Optional[str] = None) -> str:
    if explicit_mime:
        return explicit_mime
    ext = audio_path.suffix.lower()
    if ext in AUDIO_MIME_BY_EXT:
        return AUDIO_MIME_BY_EXT[ext]
    guessed, _ = mimetypes.guess_type(str(audio_path))
    return guessed or "audio/webm"


def compare_expected(
    data: Dict[str, Any],
    expected: Dict[str, Any],
    houses: List[Dict[str, Any]],
) -> Tuple[bool, List[str], Dict[str, Tuple[int, int]]]:
    """Compare extracted payload against expected values and track per-field scores."""
    errors: List[str] = []
    field_scores: Dict[str, Tuple[int, int]] = {}

    for key in CORE_EVAL_FIELDS:
        if key in expected:
            actual = data.get(key)
            expected_val = expected[key]
            matched = False
            if expected_val is None:
                matched = actual is None
            elif isinstance(expected_val, (int, float)) and not isinstance(expected_val, bool):
                if actual is not None and not isinstance(actual, bool):
                    tol = 0.05 if isinstance(expected_val, float) else 0.0
                    matched = abs(float(actual) - float(expected_val)) <= tol
            else:
                matched = actual == expected_val

            field_scores[key] = (1 if matched else 0, 1)
            if not matched:
                errors.append(f"{key}: expected {expected_val!r}, got {actual!r}")

    if "missing_fields" in expected:
        actual_missing = sorted(data.get("missing_fields", []))
        expected_missing = sorted(expected["missing_fields"])
        ok_missing = actual_missing == expected_missing
        field_scores["missing_fields"] = (1 if ok_missing else 0, 1)
        if not ok_missing:
            errors.append(f"missing_fields: expected {expected_missing}, got {actual_missing}")
        if len(data.get("followup_questions_ar", [])) != len(expected_missing):
            errors.append(
                f"followup_questions_ar count mismatch: expected {len(expected_missing)}, "
                f"got {len(data.get('followup_questions_ar', []))}"
            )

    if "expected_house_id" in expected:
        matched_house = voice_extractor.match_house_from_mention(data.get("house_mention"), houses)
        ok_house = matched_house == expected["expected_house_id"]
        field_scores["house_match"] = (1 if ok_house else 0, 1)
        if not ok_house:
            errors.append(
                f"house match: expected {expected['expected_house_id']!r}, got {matched_house!r} "
                f"(mention={data.get('house_mention')!r})"
            )

    for forbidden in expected.get("forbid_in_notes", []):
        notes_text = data.get("notes") or ""
        if forbidden in notes_text:
            errors.append(f"Clinical safety violation: forbidden phrase {forbidden!r} found in notes")

    return len(errors) == 0, errors, field_scores


def run_offline_text_eval(cases_path: Path) -> Tuple[int, int]:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    passed = 0
    failed = 0
    print("=" * 72)
    print(f"OFFLINE TEXT & POST-PROCESSING VALIDATION (NOT AUDIO ACCURACY) — {len(cases)} cases")
    print("=" * 72)
    for case in cases:
        houses = case.get("houses") or DEFAULT_HOUSES
        raw_text = json.dumps(case["simulated_model_json"], ensure_ascii=False)
        data = voice_extractor.parse_raw_json_response(raw_text)
        ok, errs, _ = compare_expected(data, case["expected"], houses)
        if ok:
            passed += 1
            print(f"[PASS] {case['id']}: {case.get('description', '')}")
        else:
            failed += 1
            print(f"[FAIL] {case['id']}: {case.get('description', '')}")
            for err in errs:
                print(f"       - {err}")

    print(f"Offline Text Validation Summary: {passed}/{len(cases)} passed, {failed} failed.")
    print("(Note: Offline text cases test deterministic parsing/sanitization only, not audio accuracy.)")
    return passed, failed


def run_live_text_eval(cases_path: Path, model_name: Optional[str] = None) -> Tuple[int, int]:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    passed = 0
    failed = 0
    print("=" * 72)
    print(f"LIVE TEXT TRANSCRIPT EXTRACTION (NOT AUDIO ACCURACY) — {len(cases)} cases")
    print("=" * 72)
    for case in cases:
        houses = case.get("houses") or DEFAULT_HOUSES
        res = voice_extractor.extract_daily_log_from_audio(
            transcript_text=case["transcript_ar"],
            houses_context=houses,
            model_name=model_name,
        )
        if res["extraction_status"] != "success":
            failed += 1
            print(f"[FAIL] {case['id']}: Live extraction failed: {res.get('extraction_error')}")
            continue
        ok, errs, _ = compare_expected(res["data"], case["expected"], houses)
        if ok:
            passed += 1
            print(f"[PASS] {case['id']}: {case.get('description', '')}")
        else:
            failed += 1
            print(f"[FAIL] {case['id']}: {case.get('description', '')}")
            for err in errs:
                print(f"       - {err}")

    print(f"Live Text Transcript Summary: {passed}/{len(cases)} passed, {failed} failed.")
    return passed, failed


def run_real_audio_eval(manifest_path: Path, model_name: Optional[str] = None) -> Tuple[int, int]:
    manifest_raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if isinstance(manifest_raw, dict):
        manifest_houses = manifest_raw.get("houses") or DEFAULT_HOUSES
        cases = manifest_raw.get("cases", [])
    elif isinstance(manifest_raw, list):
        manifest_houses = DEFAULT_HOUSES
        cases = manifest_raw
    else:
        raise ValueError("Audio manifest must be a JSON list of cases or an object with a 'cases' list.")

    if not cases:
        raise ValueError(f"Audio manifest {manifest_path} contains 0 audio cases.")

    passed = 0
    failed = 0
    field_totals: Dict[str, List[int]] = {}
    base_dir = manifest_path.resolve().parent

    print("=" * 72)
    print(f"REAL AUDIO ACCURACY EVALUATION — {len(cases)} audio files")
    print("=" * 72)

    for idx, case in enumerate(cases, start=1):
        case_id = case.get("id") or f"audio_{idx:02d}"
        audio_ref = case.get("audio_file")
        if not audio_ref:
            failed += 1
            print(f"[FAIL] {case_id}: Missing 'audio_file' path in manifest.")
            continue

        audio_path = Path(audio_ref)
        if not audio_path.is_absolute():
            audio_path = (base_dir / audio_path).resolve()

        if not audio_path.is_file():
            failed += 1
            print(f"[FAIL] {case_id}: Audio file not found: {audio_path}")
            continue

        houses = case.get("houses") or manifest_houses
        mime_type = _guess_mime_type(audio_path, case.get("mime_type"))
        audio_bytes = audio_path.read_bytes()

        res = voice_extractor.extract_daily_log_from_audio(
            audio_bytes=audio_bytes,
            mime_type=mime_type,
            houses_context=houses,
            model_name=model_name,
        )
        if res["extraction_status"] != "success":
            failed += 1
            print(f"[FAIL] {case_id} ({audio_path.name}): Gemini audio extraction failed: {res.get('extraction_error')}")
            continue

        ok, errs, f_scores = compare_expected(res["data"], case.get("expected", {}), houses)
        for fname, (hits, total) in f_scores.items():
            if fname not in field_totals:
                field_totals[fname] = [0, 0]
            field_totals[fname][0] += hits
            field_totals[fname][1] += total

        transcript_preview = (res["data"].get("transcript_ar") or "")[:90]
        if ok:
            passed += 1
            print(f"[PASS] {case_id} ({audio_path.name}) | transcript: {transcript_preview}")
        else:
            failed += 1
            print(f"[FAIL] {case_id} ({audio_path.name}) | transcript: {transcript_preview}")
            for err in errs:
                print(f"       - {err}")

    case_acc = (passed / len(cases) * 100.0) if cases else 0.0
    print("-" * 72)
    print(f"Real Audio Exact-Case Accuracy: {passed}/{len(cases)} ({case_acc:.1f}%)")
    if field_totals:
        print("Real Audio Per-Field Accuracy:")
        for fname, (hits, total) in sorted(field_totals.items()):
            pct = (hits / total * 100.0) if total else 0.0
            print(f"  - {fname}: {hits}/{total} ({pct:.1f}%)")
    return passed, failed


def main() -> int:
    parser = argparse.ArgumentParser(description="Daftar Sotak Egyptian Arabic extraction evaluator")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run offline text/post-processing validation (reported separately; NOT audio accuracy).",
    )
    parser.add_argument(
        "--live-text",
        action="store_true",
        help="Run live Gemini API on text transcripts in test_cases_ar.json (NOT audio accuracy).",
    )
    parser.add_argument(
        "--audio-manifest",
        type=str,
        default=None,
        help="Path to JSON manifest of real audio files and expected values for Real Audio Accuracy.",
    )
    parser.add_argument(
        "--cases-file",
        type=str,
        default=str(Path(__file__).resolve().parent / "test_cases_ar.json"),
        help="Path to offline/text test cases JSON.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Override GEMINI_MODEL for live/audio runs.",
    )
    args = parser.parse_args()

    # Default to --offline if no mode flag was specified
    run_offline = args.offline or (not args.live_text and not args.audio_manifest)
    total_failed = 0

    if run_offline:
        _, failed = run_offline_text_eval(Path(args.cases_file))
        total_failed += failed

    if args.live_text:
        _, failed = run_live_text_eval(Path(args.cases_file), model_name=args.model)
        total_failed += failed

    if args.audio_manifest:
        _, failed = run_real_audio_eval(Path(args.audio_manifest), model_name=args.model)
        total_failed += failed

    return 0 if total_failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
