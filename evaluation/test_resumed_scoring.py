import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


BENCHMARK = Path(__file__).resolve().parents[1] / "benchmark"
CLICKS = {
    "0FOB4CLBT2-0": (1436, 340),
    "0FOB4CLBT2-1": (1150, 530),
    "0FOB4CLBT2-2": (472, 448),
}


def response_for(item, gemini):
    x, y = CLICKS[item["data_id"]]
    if gemini:
        width, height = item["image_size"]
        x, y = round(1000 * x / width), round(1000 * y / height)
        return json.dumps([{"box_2d": [y, x, y, x]}])
    return json.dumps({"output": [{"type": "computer_call", "action": {"type": "click", "x": x, "y": y}}]})


class ResumedScoringTests(unittest.TestCase):
    def check_runner(self, gemini):
        if gemini:
            import gemini_osworld_g as module
            adapter = "Qwen2VL_Gemini"
        else:
            with patch("openai.OpenAI"):
                import operator_osworld_g as module
            adapter = "Qwen2VL_OpenAI"

        with (BENCHMARK / "OSWorld-G.json").open(encoding="utf-8") as source:
            samples = [row for row in json.load(source) if row["id"] in CLICKS]
        self.assertEqual(len(samples), 3)
        Path("annotations.json").write_text(json.dumps(samples), encoding="utf-8")
        model = Mock(task_dict={})
        options = {"prompt_type": "bbox"} if gemini else {}
        args = SimpleNamespace(prompt_type="bbox", refusal_type="explicit")
        with patch.object(module, adapter, return_value=model), patch.object(module, "args", args, create=True):
            runner = module.BenchmarkRunner(
                annotation_path="annotations.json", model_path="recorded", image_dir=str(BENCHMARK / "images"),
                refusal_type="explicit", classification_path=str(BENCHMARK / "classification_result.json"), **options,
            )
            def recorded_responses(instances, requests, *rest):
                return [response_for(item, gemini) for _, item in requests]

            model.generate_until.side_effect = recorded_responses
            self.assertEqual(runner.evaluate()["correct"], 3)
            cache = next(Path.cwd().glob("*prediction_cache_paper_prompt.json"))
            with cache.open() as f:
                predictions = json.load(f)
            middle_key = next(key for key in predictions if key.endswith("_1"))
            del predictions[middle_key]
            cache.write_text(json.dumps(predictions))
            resumed = runner.evaluate()
            self.assertEqual((resumed["new_predictions"], resumed["correct"]), (1, 3))

            cache.write_text(json.dumps(predictions))
            model.generate_until.side_effect = lambda *args: [None]
            incomplete = runner.evaluate()
            self.assertEqual((incomplete["total"], incomplete["correct"]), (3, 2))
            self.assertNotIn(middle_key, json.loads(cache.read_text()))

            Path("annotations.json").write_text(json.dumps(samples + [samples[0]]), encoding="utf-8")
            model.generate_until.side_effect = recorded_responses
            repeated = runner.evaluate()
            self.assertEqual((repeated["total"], repeated["correct"]), (4, 4))

    def test_nonconsecutive_cache_hits_and_missing_responses(self):
        for gemini in (True, False):
            with self.subTest(adapter="Gemini" if gemini else "Operator"), tempfile.TemporaryDirectory() as tmp:
                previous = Path.cwd()
                try:
                    os.chdir(tmp)
                    self.check_runner(gemini)
                finally:
                    os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
