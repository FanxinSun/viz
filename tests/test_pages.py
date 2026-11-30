"""Step 4-2: the static HTML pages: well-formed, offline, reachable from index.html and status.html, accessible, light and dark,
deterministic, and saying what STATUS.md says."""

import json
import os
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

from common import md_lines, write_file

from test_index import IndexCase
from vizkit import doc, pages, status as status_mod, style

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class Scan(HTMLParser):
    """Collects what a crawler and an accessibility check need, and the tags that are not closed as they were opened."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors, self.links, self.srcs, self.images, self.tables = [], [], [], [], [], []
        self.scripts = 0
        self.text_lines, self.main_lines, self._line, self._skip, self.in_main = [], [], [], 0, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" or any(k.startswith("on") for k in a):
            self.scripts += 1
        if tag == "a" and "href" in a:
            self.links.append(a["href"])
        if tag == "link" and "href" in a:
            self.links.append(a["href"])
        if tag in ("img", "source", "script", "iframe") and "src" in a:
            self.srcs.append(a["src"])
        if tag == "main":
            self.in_main = True
        if tag == "img":
            self.images.append(a)
            if a.get("alt"):
                self.flush()
                self._add(a["alt"])
        if tag in ("td", "th") and "".join(self._line).strip():
            self._line.append(" | ")  # the cells of a row make one line, as they do in plain_text
        if tag == "table":
            self.tables.append({"th_col": 0, "th_row": 0})
        if tag == "th" and self.tables:
            self.tables[-1]["th_col" if dict(attrs).get("scope") == "col" else "th_row"] += 1
        if tag in ("style", "title"):
            self._skip += 1
        if tag in ("h1", "h2", "h3", "p", "li", "tr", "figcaption", "pre", "summary"):
            self.flush()
        if tag in VOID:
            return
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag == "main":
            self.flush()
            self.in_main = False
        if tag in ("style", "title"):
            self._skip -= 1
        if tag in ("h1", "h2", "h3", "p", "li", "tr", "figcaption", "pre", "summary"):
            self.flush()
        if tag in VOID:
            self.errors.append(f"</{tag}> closes a void element")
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> where {self.stack[-3:]} is open")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
        else:
            self.stack.pop()

    def handle_data(self, data):
        if not self._skip:
            self._line.append(data)

    def _add(self, text):
        self.text_lines.append(text)
        if self.in_main:
            self.main_lines.append(text)

    def flush(self):
        text = re.sub(r"\s+", " ", "".join(self._line)).strip()
        text = re.sub(r"\s*\|\s*", " | ", text) if " | " in text else text
        if text:
            self._add(text)
        self._line = []

    def finish(self):
        self.flush()
        if self.stack:
            self.errors.append(f"not closed: {self.stack}")
        return self


def scan(path: Path) -> Scan:
    s = Scan()
    s.feed(path.read_text(encoding="utf-8"))
    s.close()
    return s.finish()


def luminance(h: str) -> float:
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class PagesFixture(IndexCase):
    def runTest(self):  # lets the case be instantiated for a shared fixture
        pass


class PagesCase(unittest.TestCase):
    """One built project (two iterations, figures, a probe-less ledger set) shared by the read-only tests."""

    @classmethod
    def setUpClass(cls):
        cls.f = PagesFixture()
        cls.f.setUp()
        cls.f.build_with_figures()
        cls.root = cls.f.root
        cls.out = cls.f.root / "viz" / "out"

    @classmethod
    def tearDownClass(cls):
        cls.f.doCleanups()

    def pages(self):
        return sorted(p for p in self.out.rglob("*.html") if "history" not in p.parts and "blind" not in p.parts)


class WellFormedAndOfflineTests(PagesCase):
    def test_the_expected_pages_exist(self):
        names = {p.relative_to(self.out).as_posix() for p in self.pages()}
        self.assertTrue({"status.html", "index.html", "panel.html", "changes.html"} <= names)
        cards = [p.stem for p in sorted((self.out / "figures").glob("*.json"))] + [p.stem for p in sorted((self.out / "process").glob("F4-*.json"))]
        self.assertGreater(len(cards), 10)
        for fid in cards:
            self.assertTrue(((self.out / "figures" / f"{fid}.html").is_file() or (self.out / "process" / f"{fid}.html").is_file()), fid)  # a page per figure

    def test_every_page_is_well_formed(self):
        for p in self.pages():
            s = scan(p)
            self.assertEqual(s.errors, [], p.name)
            self.assertTrue(p.read_text(encoding="utf-8").startswith("<!DOCTYPE html>\n<html lang=\"en\">"), p.name)

    def test_nothing_is_fetched_and_nothing_is_absolute(self):
        for p in self.pages():
            text = p.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"https?://|ftp://|//cdn|@import|url\(", p.name)
            self.assertNotIn(str(self.root), text, p.name)  # no absolute path of this machine
            self.assertNotIn("/home/", text, p.name)
            s = scan(p)
            for ref in s.links + s.srcs:
                self.assertFalse(ref.startswith(("/", "http:", "https:", "file:", "//")), (p.name, ref))
            self.assertEqual(s.scripts, 0, p.name)  # no JavaScript is needed for any content

    def test_a_crawl_from_index_and_status_reaches_every_page_and_every_link_resolves_inside_the_folder(self):
        seen, queue = set(), [self.out / "index.html", self.out / "status.html"]
        base = self.out.resolve()
        while queue:
            page = queue.pop()
            if page in seen:
                continue
            seen.add(page)
            s = scan(page)
            for ref in s.links + s.srcs:
                target = (page.parent / ref.split("#")[0]).resolve() if not ref.startswith("#") else page
                self.assertTrue(str(target).startswith(str(base)), (page.name, ref))  # nothing points outside viz/out/
                self.assertTrue(target.is_file(), (page.relative_to(self.out).as_posix(), ref))
                if target.suffix == ".html":
                    queue.append(self.out / target.relative_to(base))
        reached = {p.relative_to(self.out).as_posix() for p in seen}
        every = {p.relative_to(self.out).as_posix() for p in self.pages()}
        self.assertEqual(every - reached, set())

    def test_every_figure_page_has_the_table_of_its_numbers(self):
        for html in sorted(self.out.glob("figures/*.html")) + sorted(self.out.glob("process/*.html")):
            import csv as csvmod

            rows = list(csvmod.reader((html.with_suffix(".csv")).read_text(encoding="utf-8").splitlines()))
            s = scan(html)
            self.assertGreaterEqual(len(s.tables), 1, html.name)
            text = html.read_text(encoding="utf-8")
            from html import escape

            self.assertIn(f'<th scope="col">{escape(rows[0][0])}</th>', text, html.name)  # the header of the csv is the header of a table
            self.assertGreaterEqual(text.count("<tr>"), len(rows), html.name)  # one row per csv row, at least
            for ext in ("png", "pdf", "csv", "json"):
                self.assertIn(f'href="{html.stem}.{ext}"', text, html.name)
            self.assertIn("<pre>", text)  # and the text rendering


class AccessibilityAndLookTests(PagesCase):
    def test_images_have_alt_text_and_tables_have_header_cells(self):
        for p in self.pages():
            s = scan(p)
            for a in s.images:
                self.assertTrue(a.get("alt", "").strip(), (p.name, a))
            for t in s.tables:
                self.assertGreater(t["th_col"], 0, p.name)

    def test_a_verdict_is_a_word_with_a_marker_and_the_colour_is_not_the_text(self):
        text = (self.out / "index.html").read_text(encoding="utf-8")
        chips = re.findall(r'<span class="v v-(\w+)"><span class="m" aria-hidden="true">(.)</span>([^<]+)</span>', text)
        self.assertGreater(len(chips), 3)
        words = {style.VERDICT_STYLE[k][2] for k in style.VERDICT_STYLE}
        for key, marker, word in chips:
            self.assertIn(key, style.VERDICT_STYLE)
            self.assertEqual(marker, pages.MARKERS[key])
            self.assertIn(word, words)
        css = text.split("<style>")[1].split("</style>")[0]
        rule = re.search(r"\.v \{([^}]*)\}", css).group(1)
        self.assertIn("color: var(--text)", rule)  # the text of a chip is the page's text colour; the status colour is its border and its marker

    def test_the_stylesheet_has_the_light_and_the_dark_surface_and_the_contrast_is_at_least_4_5(self):
        css = (self.out / "status.html").read_text(encoding="utf-8").split("<style>")[1].split("</style>")[0]
        light = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", css.split("@media")[0]))
        dark_block = css.split("@media (prefers-color-scheme: dark)")[1].split("}")[0]
        dark = {**light, **dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", dark_block))}
        self.assertEqual((light["surface"], light["text"], dark["surface"], dark["text"]), ("#fcfcfb", "#0b0b0b", "#1a1a19", "#f0efec"))
        for scheme in (light, dark):
            for fg in ("text", "muted", "link"):
                for bg in ("surface", "raised"):
                    self.assertGreaterEqual(contrast(scheme[fg], scheme[bg]), 4.5, (fg, bg, scheme[fg], scheme[bg]))
        for name, hexcolor in (("good", "#0ca30c"), ("warning", "#fab219"), ("serious", "#ec835a"), ("critical", "#d03b3b"), ("neutral", "#9c9ca1")):
            self.assertEqual(light[f"v-{name}"], style.STATUS[name])  # the status colours are those of the figures (Appendix A)
        self.assertIn("color-scheme: light dark", css)
        self.assertIn("prefers-color-scheme: dark", css)

    def test_figures_stay_on_their_light_surface_in_both_schemes(self):
        css = (self.out / "status.html").read_text(encoding="utf-8").split("<style>")[1].split("</style>")[0]
        self.assertRegex(css, r"figure img \{[^}]*background: var\(--figure-surface\)")
        self.assertIn("--figure-surface: #ffffff", css.split("@media")[0])
        self.assertNotIn("--figure-surface", css.split("@media (prefers-color-scheme: dark)")[1].split("}")[0])  # not redefined for dark

    def test_the_navigation_marks_the_current_page_and_every_page_has_a_skip_link(self):
        for name in ("status.html", "index.html", "panel.html", "changes.html"):
            text = (self.out / name).read_text(encoding="utf-8")
            self.assertIn(f'<a href="{name}" aria-current="page">', text)
            self.assertIn('<a class="skip" href="#main">', text)
            self.assertIn('<main id="main">', text)
        fig = (self.out / "figures" / "F2-a.html").read_text(encoding="utf-8")
        self.assertIn('<a href="../status.html">Status</a>', fig)  # the figure pages are one folder down


class ContentTests(PagesCase):
    def test_status_html_says_what_the_blocks_of_the_status_page_say(self):
        status = json.loads((self.out / "status.json").read_text(encoding="utf-8"))
        want = [ln for ln in doc.plain_text(status_mod.document(status)).splitlines() if ln]
        self.assertEqual(scan(self.out / "status.html").main_lines, want)  # the same lines, in the same order

    def test_the_status_page_links_the_panel_image_to_panel_html_and_lists_the_board_and_residuals_as_tables(self):
        text = (self.out / "status.html").read_text(encoding="utf-8")
        self.assertRegex(text, r'<a href="panel.html"><img src="figures/F2-panel.png" alt="instrument panel"></a>')
        self.assertIn('<th scope="col">Blocker</th>', text)
        self.assertIn('<th scope="col">Observable</th>', text)
        self.assertIn('<th scope="row"><code>c</code></th>', text)

    def test_the_index_page_puts_the_attention_block_first_and_links_every_figure_by_thumbnail(self):
        text = (self.out / "index.html").read_text(encoding="utf-8")
        heads = re.findall(r"<h2>([^<]+)</h2>", text)
        self.assertEqual(heads, ["Attention", "Checks", "Data (D)", "Results (R)", "Progress (P)", "Commands"])
        for page in sorted((self.out / "figures").glob("*.html")) + sorted((self.out / "process").glob("*.html")):
            rel = page.relative_to(self.out).as_posix()
            self.assertIn(f'<a href="{rel}"><img src="{rel[:-5]}.png"', text, rel)  # a thumbnail that links to the page

    def test_the_panel_page_has_the_panel_large_and_one_small_trend_per_parameter_linking_to_its_page(self):
        text = (self.out / "panel.html").read_text(encoding="utf-8")
        self.assertIn('<img src="figures/F2-panel.png"', text)
        for pid in ("a", "b", "w", "c"):
            self.assertIn(f'<a href="figures/F2-{pid}.html"><img src="figures/F2-{pid}.png"', text)
            self.assertTrue((self.out / "figures" / f"F2-{pid}.html").is_file())

    def test_the_figure_page_has_the_caption_as_alt_text_the_card_and_viz_why(self):
        card = json.loads((self.out / "figures" / "F1-c.json").read_text(encoding="utf-8"))
        text = (self.out / "figures" / "F1-c.html").read_text(encoding="utf-8")
        s = scan(self.out / "figures" / "F1-c.html")
        alt = [a["alt"] for a in s.images if a["src"] == "F1-c.png"]
        self.assertEqual(alt, [card["caption"]])
        self.assertIn("<h1>F1-c — ", text)
        self.assertIn("viz why c</code></summary>", text)
        self.assertIn("EXPECTATION", text)  # the text of viz why c
        self.assertIn("producer", text)
        self.assertIn(card["producer"]["code_digest"], text)

    def test_the_changes_page_lists_every_parameter_with_the_significant_changes_first(self):
        text = (self.out / "changes.html").read_text(encoding="utf-8")
        ids = re.findall(r'<th scope="row"><a href="[^"]+"><code>([^<]+)</code>', text)
        card = json.loads((self.out / "scorecard.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(ids), sorted(r["id"] for r in card["parameters"]))
        rows = re.findall(r"<tr><th scope=\"row\"><a [^>]*><code>([^<]+)</code></a></th><td>[^<]*</td><td>[^<]*</td><td>[^<]*</td><td>(yes|no|—)</td>", text)
        flags = [sig for _, sig in rows]
        self.assertEqual(flags, sorted(flags, key=lambda x: x != "yes"))  # the significant ones first
        self.assertEqual(flags[0], "yes")  # a moved from 5 to 11
        self.assertIn("Verdict before", text)

    def test_the_first_iteration_has_nothing_to_compare_with(self):
        f = PagesFixture()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.ledgers()
        f.iteration("it1")
        text = (f.root / "viz" / "out" / "changes.html").read_text(encoding="utf-8")
        self.assertIn("is the first iteration: there is no previous iteration", text)


class RefreshTests(unittest.TestCase):
    """A command that writes a ledger, and ``viz status``, keep the pages made from the status in step with ``STATUS.md`` (step 4-4): the HTML
    form of the status page never lags behind the Markdown one. The panel, the changes and the figure pages are a build's and stay."""

    FOLLOWING = ["INDEX.md", "STATUS.md", "index.html", "index.json", "status.html", "status.json"]

    def setUp(self):
        self.f = PagesFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.out = self.f.root / "viz" / "out"

    def hashes(self):
        import hashlib

        return {p.relative_to(self.out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(self.out.rglob("*")) if p.is_file()}

    def test_before_the_first_build_there_are_no_pages_to_follow_and_only_the_markdown_page_is_refreshed(self):
        self.f.ledgers()
        code, out, err = self.f.viz("ledger", "note", "s5", "a note")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip().splitlines()[-1], "refreshed viz/out/STATUS.md and status.json (a ledger changed)")
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["STATUS.md", "status.json"])  # no scorecard yet, so no page and no index

    def test_a_ledger_command_after_a_build_rewrites_status_html_index_html_and_index_md_and_nothing_else(self):
        self.f.build_with_figures()
        before = self.hashes()
        owners = lambda: re.search(r"\*\*Open blockers by owner:\*\* user (\d+)", (self.out / "INDEX.md").read_text(encoding="utf-8")).group(1)  # noqa: E731
        users_before = int(owners())
        code, out, err = self.f.viz("block", "add", "approve the second scan", "--kind", "user_decision", "--owner", "user", "--id", "B7")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip().splitlines()[-1], "refreshed viz/out/STATUS.md, status.json, status.html, index.html, INDEX.md and index.json (a ledger changed)")
        after = self.hashes()
        self.assertEqual(sorted(n for n in after if after[n] != before.get(n)), self.FOLLOWING)  # the panel, the changes and the figure pages stay
        self.assertEqual(scan(self.out / "status.html").main_lines, md_lines((self.out / "STATUS.md").read_text(encoding="utf-8")))
        self.assertTrue(any(l.startswith("B7 (user_decision, the user, 0 days)") for l in scan(self.out / "status.html").main_lines))
        self.assertEqual(int(owners()), users_before + 1)  # and INDEX.md counts it

    def test_viz_status_after_a_change_outside_viz_rewrites_the_pages_and_a_second_time_changes_nothing(self):
        self.f.build_with_figures()
        path = self.f.root / "viz" / "ledger" / "steps.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("running now", "an edited title"), encoding="utf-8")
        self.assertEqual(self.f.viz("status")[0], 0)
        lines = scan(self.out / "status.html").main_lines
        self.assertTrue(any("an edited title" in l for l in lines))
        self.assertEqual(lines, md_lines((self.out / "STATUS.md").read_text(encoding="utf-8")))
        again = self.hashes()
        self.assertEqual(self.f.viz("status")[0], 0)
        self.assertEqual(self.hashes(), again)

    def test_a_status_right_after_a_build_writes_the_pages_the_build_wrote(self):
        self.f.build_with_figures()
        built = self.hashes()
        self.assertEqual(self.f.viz("status")[0], 0)
        self.assertEqual(self.hashes(), built)  # the same bytes: the build and the refresh make the pages from one structure

    def test_a_page_that_cannot_be_made_is_said_and_never_fails_the_command_it_follows(self):
        from unittest import mock

        self.f.build_with_figures()
        with mock.patch("vizkit.index.refresh", side_effect=RuntimeError("boom")):
            code, out, err = self.f.viz("block", "add", "x", "--kind", "other", "--owner", "user", "--id", "B8")
            self.assertEqual(code, 0, err)  # the blocker is written
            self.assertIn("note: the pages made from the status were not refreshed (RuntimeError: boom); viz build writes them", out)
            self.assertEqual(out.strip().splitlines()[-1], "refreshed viz/out/STATUS.md and status.json (a ledger changed)")  # and it says what it did refresh
            code, out, err = self.f.viz("status")
            self.assertEqual(code, 0)
            self.assertTrue(out.startswith("# STATUS — proj"))  # the page is printed as ever, the note goes to stderr
            self.assertIn("RuntimeError: boom", err)

    def test_a_figure_without_a_page_gets_one_with_the_refresh(self):
        self.f.build_with_figures()
        page = self.out / "figures" / "F2-panel.html"
        page.unlink()
        self.assertEqual(self.f.viz("status")[0], 0)
        self.assertTrue(page.is_file())
        self.assertEqual(scan(self.out / "index.html").errors, [])


class DeterminismTests(PagesCase):
    def snapshot(self):
        return {p.relative_to(self.out).as_posix(): p.read_bytes() for p in self.pages()}

    def test_the_same_inputs_give_the_same_bytes_and_a_later_build_differs_only_in_the_built_line(self):
        first = self.snapshot()
        self.assertEqual(self.f.build(figures=True)[0], 0)
        self.assertEqual(self.snapshot(), first)  # the same second again: byte for byte
        import unittest.mock as mock

        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T17:30:00"}):  # later the same day: the ages are the same
            self.assertEqual(self.f.build(figures=True)[0], 0)
        later = self.snapshot()
        self.assertEqual(set(later), set(first))
        keep = lambda b: [ln for ln in b.decode("utf-8").splitlines() if "data-built-at" not in ln and "built 20" not in ln]  # noqa: E731
        for name in first:
            self.assertEqual(keep(later[name]), keep(first[name]), name)
        self.assertNotEqual(later["status.html"], first["status.html"])  # (the built line did change)


class HousekeepingTests(PagesCase):
    def test_the_build_does_not_report_its_own_pages_as_orphan_figure_files(self):
        card = json.loads((self.out / "scorecard.json").read_text(encoding="utf-8"))
        self.assertEqual(card["checks"], [])
        self.assertEqual(self.f.build(figures=True)[0], 0)

    def test_a_page_whose_figure_is_gone_is_removed_by_the_next_build(self):
        f = PagesFixture()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.ledgers()
        f.iteration("it1")
        self.assertEqual(f.build(figures=True)[0], 0)
        out = f.root / "viz" / "out"
        write_file(out / "figures" / "F9-ghost.html", "<p>stale</p>")  # a page of a figure that no longer exists
        self.assertEqual(f.build()[0], 0)  # (no figures drawn: only the pages are written)
        self.assertFalse((out / "figures" / "F9-ghost.html").exists())


if __name__ == "__main__":
    unittest.main()
