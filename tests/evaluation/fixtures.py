"""Small synthetic text/time fixtures, never actual recordings or corpus evidence."""
from copy import deepcopy


def reference():
    return {
        "schema_version": 1, "dataset_id": "fixture_private_dataset",
        "kind": "synthetic", "authorization": {"basis": "synthetic"},
        "normalization": "nfc-drop-whitespace-v1",
        "items": [
            {"id":"one","split":"holdout","speaker_id":"fixture_speaker_a","source_group":"fixture_source_a",
             "strata":["near_field","numbers"],"reference_status":"scorable","source_text":"甲乙",
             "duration_ms":2000,"latency_group":"warm"},
            {"id":"two","split":"holdout","speaker_id":"fixture_speaker_b","source_group":"fixture_source_b",
             "strata":["far_field","noise"],"reference_status":"scorable","source_text":"丙丁",
             "duration_ms":1000,"latency_group":"cold"},
            {"id":"three","split":"holdout","speaker_id":"fixture_speaker_c","source_group":"fixture_source_c",
             "strata":["overlap"],"reference_status":"unintelligible","source_text":None,
             "duration_ms":300,"latency_group":"short"},
            {"id":"dev","split":"development","speaker_id":"fixture_speaker_dev","source_group":"fixture_source_dev",
             "strata":["terms"],"reference_status":"scorable","source_text":"development-only",
             "duration_ms":1000,"latency_group":"warm"},
        ],
    }


def review(reviewer="fixture_reviewer_a", score=4, errors=None):
    return {"reviewer_id":reviewer,"fidelity":score,"major_errors":[] if errors is None else errors}


def result(item="one", source="甲乙", translation="fixture_private_translation"):
    return {"id":item,"asr":{"status":"ok","text":source},
            "mt":{"status":"ok","text":translation,"reviews":[],"adjudication":None},
            "timing":None}


def timing(start=1000, end=2000, partial=1100, source=2200, translation=2500):
    return {"clock_domain":"same-client-monotonic","speech_start_ms":start,"speech_end_ms":end,
            "partial_render_ms":partial,"source_final_render_ms":source,"translation_final_render_ms":translation}


def results():
    value=result()
    value["mt"]["reviews"]=[review(),review("fixture_reviewer_b")]
    value["timing"]=timing()
    return {"schema_version":1,"dataset_id":"fixture_private_dataset","run_id":"fixture_private_run",
            "model_profile":"fixture_unexecuted_model","evidence_kind":"synthetic","translation_input":"asr-output",
            "conditions":{"hardware_profile":"fixture_private_hardware","network_profile":"fixture_private_network",
                          "concurrency":1,"model_warmup":"mixed"},
            "results":[value]}
