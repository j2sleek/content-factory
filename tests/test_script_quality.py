"""Tests for the deterministic script quality checks."""
import unittest

from scripts.script_quality import (
    format_feedback,
    sentence_openings,
    split_names,
    validate_script,
)

DEAL = {
    "Startup Name": "Minicor",
    "Founders": "Saheed Akinbile, Faizaan Chishtie",
    "Lead Investor": "IA Ventures",
    "Investors": "IA Ventures, Y Combinator, Paul Graham",
}

GOOD_SENTENCES = [
    "Minicor has raised 3.8 million dollars in a seed round led by IA Ventures.",
    "Saheed Akinbile and Faizaan Chishtie started the company to connect AI agents to older desktop software.",
    "Akinbile previously built integrations at a payments processor, while Chishtie worked on developer tooling.",
    "Y Combinator backed the team through its accelerator, and Paul Graham is listed among the earlier investors.",
    "The product lets an AI assistant read and write data inside programs that never shipped an API.",
    "Banks, insurers, and logistics groups still run critical workflows on software written two decades ago.",
    "Minicor sells to operations teams that cannot replace those systems but want automation on top of them.",
    "The company is headquartered in San Francisco and hires engineers across North America and West Africa.",
    "Its connector library covers forty desktop applications, including legacy accounting and claims tools.",
    "Customers pay a per-seat subscription, with enterprise contracts priced by the number of connectors deployed.",
    "IA Ventures led the round after a year of diligence that included interviews with twelve mutual customers.",
    "The fresh capital will fund a second connector team and a support hub in Accra, the company said.",
    "Minicor plans to double its engineering headcount to thirty by the end of next year.",
    "The company will also certify partners who can install and maintain connectors for large employers.",
    "Revenue has grown fourfold since the previous financing, according to a person familiar with the numbers.",
    "That earlier round was raised in 2024 and included several angel investors from the enterprise software sector.",
]


def build_script(sentences=None):
    return " ".join(sentences or GOOD_SENTENCES)


class ValidateScriptTests(unittest.TestCase):
    def test_specific_script_passes(self):
        entry = {"id": "deal-1", "voiceover_script": build_script()}
        self.assertEqual(validate_script(entry, DEAL), [])

    def test_empty_script_is_rejected(self):
        issues = validate_script({"id": "deal-1", "voiceover_script": ""}, DEAL)
        self.assertIn("voiceover_script is empty", issues)

    def test_short_script_is_rejected(self):
        entry = {"id": "deal-1", "voiceover_script": "Minicor raised money from IA Ventures."}
        issues = validate_script(entry, DEAL)
        self.assertTrue(any("words" in issue for issue in issues))

    def test_generic_closing_is_rejected(self):
        sentences = GOOD_SENTENCES + [
            "This funding round highlights continued investor confidence in Minicor's business model and its potential for growth."
        ]
        issues = validate_script({"voiceover_script": build_script(sentences)}, DEAL)
        self.assertTrue(any("banned phrasing" in issue for issue in issues))

    def test_generic_use_of_funds_sentence_is_rejected(self):
        sentences = GOOD_SENTENCES + [
            "The funding will support the company's efforts to scale its platform, expand its operations, and reach more customers across its target markets."
        ]
        issues = validate_script({"voiceover_script": build_script(sentences)}, DEAL)
        self.assertTrue(any("use-of-funds" in issue for issue in issues))

    def test_vague_investor_reference_is_rejected(self):
        sentences = list(GOOD_SENTENCES)
        sentences[3] = "Y Combinator backed the team, with participation from several investors and others."
        issues = validate_script({"voiceover_script": build_script(sentences)}, DEAL)
        self.assertTrue(any("vague investor reference" in issue for issue in issues))

    def test_missing_founder_is_reported(self):
        sentences = [s for s in GOOD_SENTENCES if "Chishtie" not in s]
        issues = validate_script({"voiceover_script": build_script(sentences)}, DEAL)
        self.assertTrue(any("Chishtie" in issue for issue in issues))

    def test_missing_lead_investor_is_reported(self):
        deal = dict(DEAL, **{"Lead Investor": "Sequoia Capital"})
        issues = validate_script({"voiceover_script": build_script()}, deal)
        self.assertTrue(any("Sequoia" in issue for issue in issues))

    def test_missing_company_is_reported(self):
        sentences = [s.replace("Minicor", "The startup") for s in GOOD_SENTENCES]
        issues = validate_script({"voiceover_script": build_script(sentences)}, DEAL)
        self.assertTrue(any("company name is missing" in issue for issue in issues))

    def test_repeated_openings_are_reported(self):
        sentences = GOOD_SENTENCES + [
            "The company hired a support team.",
            "The company opened an office.",
            "The company signed a partner.",
        ]
        issues = validate_script({"voiceover_script": build_script(sentences)}, DEAL)
        self.assertTrue(any("start the same way" in issue for issue in issues))

    def test_placeholder_is_rejected(self):
        sentences = GOOD_SENTENCES + ["The valuation is [TBD] according to the filing."]
        issues = validate_script({"voiceover_script": build_script(sentences)}, DEAL)
        self.assertTrue(any("placeholder" in issue for issue in issues))

    def test_meta_sentence_about_missing_facts_is_rejected(self):
        sentences = GOOD_SENTENCES + [
            "Details about the lead investor were not disclosed in the available information."
        ]
        issues = validate_script({"voiceover_script": build_script(sentences)}, DEAL)
        self.assertTrue(any("missing facts" in issue for issue in issues))

    def test_templated_closer_is_rejected(self):
        for closer in (
            "Minicor now moves forward with a larger engineering team.",
            "The company enters this next phase with fresh capital.",
        ):
            issues = validate_script(
                {"voiceover_script": build_script(GOOD_SENTENCES + [closer])}, DEAL
            )
            self.assertTrue(
                any("templated closer" in issue for issue in issues), closer
            )

    def test_multiple_missing_fact_sentences_are_rejected(self):
        sentences = GOOD_SENTENCES + [
            "The valuation was not disclosed.",
            "Customer numbers were not specified.",
        ]
        issues = validate_script({"voiceover_script": build_script(sentences)}, DEAL)
        self.assertTrue(any("missing information" in issue for issue in issues))


class HelperTests(unittest.TestCase):
    def test_split_names_handles_commas_and_and(self):
        self.assertEqual(
            split_names("Saheed Akinbile and Faizaan Chishtie, Paul Graham"),
            ["Saheed Akinbile", "Faizaan Chishtie", "Paul Graham"],
        )

    def test_split_names_accepts_lists(self):
        self.assertEqual(split_names(["Alpha Beta", "Gamma Delta"]), ["Alpha Beta", "Gamma Delta"])

    def test_sentence_openings_uses_first_two_words(self):
        openings = sentence_openings("Minicor raised money. Minicor hired staff. IA Ventures led.")
        self.assertEqual(openings, ["minicor raised", "minicor hired", "ia ventures"])

    def test_format_feedback_lists_ids_and_issues(self):
        text = format_feedback([("deal-1", ["script is 40 words", "banned phrasing"])])
        self.assertIn("deal-1", text)
        self.assertIn("script is 40 words", text)
        self.assertIn("banned phrasing", text)


if __name__ == "__main__":
    unittest.main()
