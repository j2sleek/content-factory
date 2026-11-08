#!/usr/bin/env python3
"""Tests for the deterministic SEO title/description helpers."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.title_utils import (
    build_roundup_title,
    build_seo_title,
    build_youtube_description,
    choose_title_formula,
    format_amount_long,
    format_amount_short,
    load_channel_metadata,
    validate_title,
)


class TitleUtilsTests(unittest.TestCase):
    def setUp(self):
        self.channel = load_channel_metadata()

    def test_channel_metadata_loads(self):
        self.assertEqual(self.channel["name"], "The Africa Startup Ledger")
        self.assertIn("#AfricanStartups", self.channel["hashtags"])
        self.assertEqual(self.channel["title"]["target_max_chars"], 70)
        self.assertEqual(self.channel["brand"]["colors"]["gold"], "#E8B44A")
        self.assertIn("end-card-3840x2160.png", self.channel["brand"]["assets"]["end_card_4k"])
        self.assertTrue(self.channel["brand"]["music_theme"].endswith(".mp3"))

    def test_amount_formatting(self):
        self.assertEqual(format_amount_short("12000000", "USD"), "$12M")
        self.assertEqual(format_amount_short("1500000000", "USD"), "$1.5B")
        self.assertEqual(format_amount_short("500000", "KES"), "KSh 500K")
        self.assertEqual(format_amount_short("USD 12M", "USD"), "$12M")
        self.assertEqual(format_amount_short("US$ 1.5B", "USD"), "$1.5B")
        self.assertEqual(format_amount_long("12000000", "USD"), "$12 million")
        self.assertEqual(format_amount_short("", "USD"), "")

    def test_well_known_company_formula(self):
        deal = {
            "Startup Name": "Flutterwave",
            "Amount": "250000000",
            "Currency": "USD",
            "Round": "Series D",
            "Countries": "Nigeria",
            "Sector": "Fintech",
            "Company Awareness": "well_known",
            "Use Of Funds": "expand across Africa",
        }
        self.assertEqual(choose_title_formula(deal), "well_known_company")
        title = build_seo_title(deal, self.channel)
        self.assertTrue(title.startswith("Flutterwave Raises $250M Series D"))
        self.assertLessEqual(len(title), 70)
        self.assertEqual(validate_title(title, self.channel), [])

    def test_emerging_company_front_loads_country_and_sector(self):
        deal = {
            "Startup Name": "KoboPay",
            "Amount": "12000000",
            "Currency": "USD",
            "Round": "Series A",
            "Countries": "Nigeria",
            "Sector": "Fintech",
            "Company Awareness": "unknown",
            "Lead Investor Notability": "unknown",
            "Use Of Funds": "grow payments",
        }
        self.assertEqual(choose_title_formula(deal), "emerging_company")
        title = build_seo_title(deal, self.channel)
        self.assertTrue(title.startswith("Nigeria Fintech Startup KoboPay Raises $12M"))
        self.assertLessEqual(len(title), 70)
        self.assertIn("to grow payments", title.lower())

    def test_notable_investor_formula(self):
        deal = {
            "Startup Name": "KoboPay",
            "Amount": "5000000",
            "Currency": "USD",
            "Round": "Seed",
            "Countries": "Nigeria",
            "Sector": "Fintech",
            "Lead Investor": "Partech",
            "Company Awareness": "unknown",
            "Lead Investor Notability": "notable",
            "Use Of Funds": "grow its payments network",
        }
        self.assertEqual(choose_title_formula(deal), "notable_investor")
        title = build_seo_title(deal, self.channel)
        self.assertTrue(title.startswith("Partech Leads $5M Seed in KoboPay"))
        self.assertLessEqual(len(title), 70)

    def test_decimal_amount_is_not_split(self):
        deal = {
            "Startup Name": "NoorNation",
            "Amount": "1050000",
            "Currency": "USD",
            "Round": "Seed",
            "Countries": "Egypt",
            "Sector": "Clean Energy",
            "Lead Investor": "Partech",
            "Lead Investor Notability": "notable",
        }
        title = build_seo_title(deal, self.channel)
        self.assertIn("$1.1M", title)
        self.assertNotIn("$1. 1M", title)

    def test_recommended_formula_falls_back_when_facts_are_missing(self):
        deal = {
            "Startup Name": "KoboPay",
            "Amount": "5000000",
            "Currency": "USD",
            "Round": "Seed",
            "Countries": "Nigeria",
            "Sector": "Fintech",
            "Recommended Title Formula": "notable_investor",
        }
        self.assertNotEqual(choose_title_formula(deal), "notable_investor")
        title = build_seo_title(deal, self.channel)
        self.assertTrue(title.startswith("Nigeria Fintech Startup KoboPay"))

    def test_analysis_without_country_has_no_trailing_preposition(self):
        deal = {
            "Startup Name": "KoboPay",
            "Amount": "5000000",
            "Currency": "USD",
            "Round": "Seed",
            "Sector": "Fintech",
            "Recommended Title Formula": "analysis",
        }
        title = build_seo_title(deal, self.channel)
        self.assertNotIn(" in", title.lower()[-4:])
        self.assertIn("Fintech", title)

    def test_missing_outcome_is_not_invented(self):
        deal = {
            "Startup Name": "KoboPay",
            "Amount": "5000000",
            "Currency": "USD",
            "Round": "Seed",
            "Countries": "Nigeria",
            "Sector": "Fintech",
            "Company Awareness": "emerging",
        }
        title = build_seo_title(deal, self.channel)
        self.assertNotIn(" to ", title)
        self.assertTrue(title.startswith("Nigeria Fintech Startup KoboPay Raises $5M Seed"))

    def test_missing_amount_uses_funding_wording(self):
        deal = {
            "Startup Name": "KoboPay",
            "Countries": "Nigeria",
            "Sector": "Fintech",
            "Company Awareness": "unknown",
        }
        title = build_seo_title(deal, self.channel)
        self.assertIn("KoboPay", title)
        self.assertNotIn("$", title)
        self.assertNotIn("None", title)

    def test_description_uses_only_supplied_facts(self):
        deal = {
            "Startup Name": "KoboPay",
            "Amount": "12000000",
            "Currency": "USD",
            "Round": "Series A",
            "Countries": "Nigeria",
            "Sector": "Fintech",
            "Description": "builds payment tools for small businesses",
            "Lead Investor": "Partech",
            "Investors": "Partech, Y Combinator",
            "Use Of Funds": "expand across West Africa",
            "URL": "https://example.com/kobopay",
        }
        description = build_youtube_description(deal, self.channel)
        self.assertIn("KoboPay has raised $12 million in its Series A funding round.", description)
        self.assertIn("Partech", description)
        self.assertIn("Source: https://example.com/kobopay", description)
        self.assertIn(self.channel["tagline"], description)
        self.assertIn("#AfricanStartups", description)
        self.assertNotIn("valuation", description.lower())

    def test_validation_flags_clickbait_and_length(self):
        self.assertIn(
            "clickbait",
            validate_title("You won't believe this startup raised $10M", self.channel),
        )
        self.assertTrue(
            any(issue.startswith("too_long") for issue in validate_title("A" * 90, self.channel))
        )
        self.assertIn("hashtag_in_title", validate_title("KoboPay Raises $10M #Fintech", self.channel))

    def test_duplicate_title_avoidance(self):
        deal = {
            "Startup Name": "KoboPay",
            "Amount": "5000000",
            "Currency": "USD",
            "Round": "Seed",
            "Countries": "Nigeria",
            "Sector": "Fintech",
            "Company Awareness": "emerging",
        }
        first = build_seo_title(deal, self.channel)
        second = build_seo_title(deal, self.channel, avoid={first})
        self.assertNotEqual(first.lower(), second.lower())

    def test_roundup_title(self):
        deals = [
            {"Startup Name": "A", "Amount": "12000000", "Currency": "USD"},
            {"Startup Name": "B", "Amount": "3000000", "Currency": "USD"},
        ]
        title = build_roundup_title(deals, self.channel)
        self.assertEqual(
            title, "This Week in African Startup Funding: $15M Across 2 Deals"
        )
        self.assertLessEqual(len(title), 70)

    def test_roundup_omits_total_when_currencies_are_mixed(self):
        deals = [
            {"Startup Name": "A", "Amount": "12000000", "Currency": "USD"},
            {"Startup Name": "B", "Amount": "500000000", "Currency": "NGN"},
        ]
        title = build_roundup_title(deals, self.channel)
        self.assertEqual(
            title, "This Week in African Startup Funding: 2 Deals to Know"
        )

    def test_roundup_sums_usd_equivalents(self):
        deals = [
            {"Startup Name": "A", "Amount": "12000000", "Currency": "USD"},
            {
                "Startup Name": "B",
                "Amount": "500000000",
                "Currency": "NGN",
                "Amount USD": "3000000",
            },
        ]
        title = build_roundup_title(deals, self.channel)
        self.assertEqual(
            title, "This Week in African Startup Funding: $15M Across 2 Deals"
        )


if __name__ == "__main__":
    unittest.main()
