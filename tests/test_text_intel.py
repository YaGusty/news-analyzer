from scripts import text_intel, discord_notifier


def test_parse_rss_and_atom_feeds():
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>Federal Reserve Monetary Policy</title>
        <item>
          <title>Federal Reserve issues FOMC statement</title>
          <link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm</link>
          <description>&lt;p&gt;The Committee decided to &lt;b&gt;increase the target range&lt;/b&gt; because inflation remains elevated.&lt;/p&gt;</description>
          <pubDate>Wed, 09 Dec 2026 19:00:00 GMT</pubDate>
          <guid>fomc-20261209</guid>
        </item>
      </channel>
    </rss>"""
    items = text_intel.parse_rss_xml(rss_xml, "fed_monetary", "Federal Reserve (Monetary Policy)")
    assert len(items) == 1
    it = items[0]
    assert it["id"].startswith("rss_")
    assert "FOMC statement" in it["title"]
    assert "<p>" not in it["summary"]
    assert "increase the target range" in it["summary"]
    assert "น. (ไทย)" in it["date_bkk"]
    assert "EST" in it["date_ny"]

    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <title>BLS Feed</title>
      <entry>
        <id>urn:bls:cpi:20261210</id>
        <title>Consumer Price Index - November 2026</title>
        <link href="https://www.bls.gov/news.release/cpi.nr0.htm"/>
        <updated>2026-12-10T13:30:00Z</updated>
        <summary>Disinflation slowed slightly while shelter moderated.</summary>
      </entry>
    </feed>"""
    atom_items = text_intel.parse_rss_xml(atom_xml, "bls_latest", "US Bureau of Labor Statistics (BLS)")
    assert len(atom_items) == 1
    assert atom_items[0]["link"] == "https://www.bls.gov/news.release/cpi.nr0.htm"
    assert text_intel.is_market_moving_release(atom_items[0]) is True


def test_score_macro_tone_and_embed_formatting():
    hawk = text_intel.score_macro_tone(
        "Federal Reserve issues FOMC statement",
        "The Committee decided to increase the target range due to persistent inflation and upside risks to inflation.",
    )
    assert hawk["tone"] == "HAWKISH"
    assert hawk["score"] >= 4
    assert hawk["confidence"] == "HIGH"

    dove = text_intel.score_macro_tone(
        "Fed Chair Warsh Speech",
        "Given disinflation progress and cooling labor conditions, the Committee sees scope to lower the target range.",
    )
    assert dove["tone"] == "DOVISH"
    assert dove["score"] <= -4
    assert dove["confidence"] == "HIGH"

    neut = text_intel.score_macro_tone("Federal Reserve publishes annual schedule", "Routine administrative calendar notice.")
    assert neut["tone"] == "NEUTRAL"
    assert text_intel.is_market_moving_release({"source_key": "fed_speeches", "title": "Community Banking Conference", "summary": "Routine"}) is False

    item = {
        "id": "rss_1",
        "source_key": "fed_monetary",
        "source_label": "Federal Reserve (Monetary Policy)",
        "title": "Federal Reserve issues FOMC statement",
        "summary": "The Committee decided to increase the target range as inflation remains elevated.",
        "link": "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm",
        "date_bkk": "2026-12-10 02:00 น. (ไทย)",
        "date_ny": "2026-12-09 02:00 PM EST",
        "timestamp_utc": 1796842800.0,
    }
    analysis = text_intel.analyze_official_release(item, use_ai=False)
    assert analysis["tone"] == "HAWKISH"
    payload = discord_notifier.format_statement_tone_embed(analysis)
    embed = payload["embeds"][0]
    assert "[OFFICIAL TONE]" in embed["title"]
    assert embed["color"] == discord_notifier.COLOR_RED
