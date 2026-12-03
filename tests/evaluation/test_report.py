"""Offline report aggregation only: synthetic text, declared clocks, no model/audio."""
import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
if str(HERE) not in sys.path:sys.path.insert(0,str(HERE))
from fixtures import reference,results,result,review,timing
from tooling.offline_evaluation.report import evaluate,document_digest
from tooling.offline_evaluation.metrics import align_characters
from tooling.offline_evaluation.schema import EvaluationSchemaError


class ReportTests(unittest.TestCase):
    def test_default_holdout_keeps_missing_results_in_asr_denominator(self):
        report=evaluate(reference(),results())
        self.assertEqual(report['scope']['selected_items'],3)
        self.assertEqual(report['asr']['reference_units'],4)
        self.assertEqual(report['asr']['distance'],2)
        self.assertEqual(report['asr']['deletions'],2)
        self.assertEqual(report['asr']['results_missing'],2)
        self.assertEqual(report['asr']['unintelligible'],1)
        self.assertEqual(report['asr']['cer'],0.5)
        self.assertEqual(report['product_acceptance'],'not_evaluated')
        self.assertEqual(report['release_gate'],'not_evaluated')

    def test_failed_not_run_and_empty_success_are_distinct_but_never_deleted(self):
        for status,text in [('failed',None),('not_run',None),('ok','')]:
            run=results();run['results'][0]['asr']={'status':status,'text':text}
            run['results'][0]['mt']={'status':'not_run','text':None,'reviews':[],'adjudication':None}
            run['results'][0]['timing']=None
            report=evaluate(reference(),run)
            self.assertEqual(report['asr']['distance'],4)
            self.assertEqual(report['asr'][status],1)
            self.assertEqual(report['asr']['empty_ok'],int(status=='ok'))

    def test_unintelligible_preserves_coverage_but_cannot_create_cer_denominator(self):
        ref=reference();ref['items']=[ref['items'][2]]
        run=results();run['results']=[result('three','synthetic uncertain')]
        report=evaluate(ref,run)
        self.assertEqual(report['asr']['expected'],1)
        self.assertEqual(report['asr']['unintelligible'],1)
        self.assertEqual(report['asr']['reference_units'],0)
        self.assertIsNone(report['asr']['cer'])

    def test_empty_selected_split_has_explicit_empty_flag_and_null_metrics(self):
        ref=reference();ref['items']=[ref['items'][3]]
        run=results();run['results']=[]
        report=evaluate(ref,run)
        self.assertTrue(report['scope']['empty_selection'])
        self.assertEqual(report['asr']['expected'],0)
        self.assertIsNone(report['asr']['cer'])
        self.assertIsNone(report['translation']['mean_fidelity'])
        self.assertEqual(report['strata'],{})

    def test_strata_overlap_is_reported_without_recomputing_alignment_or_changing_totals(self):
        ref=reference();run=results()
        with patch('tooling.offline_evaluation.report.align_characters',wraps=align_characters)as align:
            report=evaluate(ref,run)
        self.assertEqual(align.call_count,2)
        self.assertEqual(report['strata']['near_field']['asr'],report['strata']['numbers']['asr'])
        self.assertEqual(report['asr']['reference_units'],4)
        self.assertIn('strata_overlap_counts_are_not_additive',report['limitations'])

    def test_report_contains_no_input_ids_text_reviewers_paths_or_condition_labels(self):
        report=evaluate(reference(),results())
        encoded=json.dumps(report,ensure_ascii=False)
        for secret in ('fixture_private_dataset','fixture_private_run','fixture_unexecuted_model','fixture_speaker',
                       'fixture_source','fixture_private_translation','fixture_reviewer','fixture_private_hardware',
                       'fixture_private_network','甲乙','丙丁','development-only'):
            self.assertNotIn(secret,encoded)
        self.assertEqual(len(report['reference_document_sha256']),64)
        self.assertEqual(len(report['results_document_sha256']),64)

    def test_hashes_and_report_are_deterministic_and_inputs_are_detached(self):
        ref=reference();run=results();before=copy.deepcopy((ref,run))
        one=evaluate(ref,run);two=evaluate(ref,run)
        self.assertEqual(one,two);self.assertEqual((ref,run),before)
        self.assertEqual(document_digest(ref),document_digest(dict(reversed(list(ref.items())))))
        run['results'][0]['asr']['text']='changed'
        self.assertNotEqual(evaluate(ref,run)['results_document_sha256'],one['results_document_sha256'])

    def test_one_or_no_human_review_is_a_gap_not_a_high_score(self):
        run=results()
        for reviews,key in [([], 'review_missing'),([review()], 'single_review')]:
            run['results'][0]['mt']['reviews']=reviews
            report=evaluate(reference(),run)
            self.assertEqual(report['translation'][key],1)
            self.assertEqual(report['translation']['rated'],0)
            self.assertIsNone(report['translation']['mean_fidelity'])
            self.assertEqual(report['translation']['expected'],3)

    def test_disagreement_without_adjudication_stays_pending_and_major_errors_are_not_suppressed(self):
        run=results();run['results'][0]['mt']['reviews']=[review(score=5),review('fixture_reviewer_b',score=2,errors=['number'])]
        pending=evaluate(reference(),run)['translation']
        self.assertEqual(pending['pending_adjudication'],1);self.assertEqual(pending['rated'],0)
        self.assertEqual(pending['observed_major_error_flags']['number'],1)
        self.assertEqual(pending['unresolved_major_error_flags']['number'],1)
        self.assertEqual(pending['major_error_items']['number'],0)
        self.assertEqual(pending['major_error_items_denominator'],'rated_items_only_accepted_review_or_adjudication')
        run['results'][0]['mt']['adjudication']=review('fixture_adjudicator',score=3,errors=['number','negation'])
        judged=evaluate(reference(),run)['translation']
        self.assertEqual(judged['adjudicated'],1);self.assertEqual(judged['mean_fidelity'],3)
        self.assertEqual(judged['major_error_items']['number'],1)
        self.assertEqual(judged['major_error_items']['negation'],1)

    def test_single_review_flags_and_adjudicated_dismissals_stay_visible_without_inflating_score(self):
        run=results();run["results"][0]["mt"]["reviews"]=[review(errors=["number"])]
        pending=evaluate(reference(),run)["translation"]
        self.assertEqual(pending["rated"],0);self.assertEqual(pending["unresolved_major_error_flags"]["number"],1)
        run["results"][0]["mt"]["reviews"].append(review("fixture_reviewer_b",errors=[]))
        run["results"][0]["mt"]["adjudication"]=review("fixture_adjudicator",score=4,errors=[])
        judged=evaluate(reference(),run)["translation"]
        self.assertEqual(judged["rated"],1);self.assertEqual(judged["major_error_items"]["number"],0)
        self.assertEqual(judged["observed_major_error_flags"]["number"],1)
        self.assertEqual(judged["unresolved_major_error_flags"]["number"],0)

    def test_agreement_uses_error_sets_not_review_order_and_never_machine_translation_similarity(self):
        run=results();run['results'][0]['mt']['reviews']=[review(errors=['number','negation']),review('fixture_reviewer_b',errors=['negation','number'])]
        report=evaluate(reference(),run)
        self.assertEqual(report['translation']['dual_agreement'],1)
        self.assertEqual(report['translation']['fidelity_histogram']['4'],1)
        self.assertNotIn('bleu',json.dumps(report).lower())

    def test_latency_anchors_and_warm_cold_short_groups_never_mix(self):
        run=results();other=result('two','丙丁');other['timing']=timing(5000,6000,5500,7000,8000);run['results'].append(other)
        report=evaluate(reference(),run)['latency']['groups']
        self.assertEqual(report['warm']['first_partial']['p95_ms'],100)
        self.assertEqual(report['warm']['source_final']['p95_ms'],200)
        self.assertEqual(report['warm']['translation_final']['p95_ms'],500)
        self.assertEqual(report['cold']['translation_final']['p95_ms'],2000)
        self.assertEqual(report['short']['translation_final']['missing'],1)
        self.assertIsNone(report['short']['translation_final']['p95_ms'])

    def test_missing_render_is_not_zero_latency_or_a_success_and_percentiles_include_actual_outliers(self):
        ref=reference();ref['items']=[ref['items'][0],{**ref['items'][0],'id':'other'}]
        run=results();other=result('other');other['timing']=timing(0,100,10,100,10100);run['results'].append(other)
        report=evaluate(ref,run)['latency']['groups']['warm']
        self.assertEqual(report['translation_final']['count'],2)
        self.assertEqual(report['translation_final']['p50_ms'],500)
        self.assertEqual(report['translation_final']['p95_ms'],10000)
        run['results'][1]['timing']=None
        report=evaluate(ref,run)['latency']['groups']['warm']
        self.assertEqual(report['translation_final']['missing'],1)
        self.assertEqual(report['translation_final']['p95_ms'],500)

    def test_operator_attestation_remains_unverified_and_does_not_create_acceptance(self):
        ref=reference();ref['kind']='operator-attested';ref['authorization']={'basis':'operator-attested','evidence_sha256':'a'*64,'purpose':'local-evaluation'}
        run=results();run['evidence_kind']='operator-attested'
        report=evaluate(ref,run)
        self.assertEqual(report['authorization'],'operator_attestation_not_independently_verified')
        self.assertEqual(report['release_gate'],'not_evaluated')

    def test_other_split_is_validated_and_cannot_hide_leakage_or_extra_results(self):
        ref=reference();ref['items'][3]['speaker_id']=ref['items'][0]['speaker_id']
        with self.assertRaises(EvaluationSchemaError):evaluate(ref,results())
        ref=reference();run=results();run['results'].append(result('unknown'))
        with self.assertRaises(EvaluationSchemaError):evaluate(ref,run,split='development')

    def test_reference_source_translation_path_is_declared_separately_from_pipeline(self):
        run=results();run['translation_input']='reference-source';run['results'][0]['asr']={'status':'not_run','text':None}
        run['results'][0]['timing']=timing(partial=None,source=None)
        report=evaluate(reference(),run)
        self.assertEqual(report['translation_input'],'reference-source')
        self.assertEqual(report['translation']['rated'],1)
        self.assertEqual(report['asr']['deletions'],4)
        self.assertEqual(report['latency']['groups']['warm']['source_final']['missing'],1)


if __name__=='__main__':unittest.main()
