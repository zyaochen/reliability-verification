"""Tests for check_book.py: python3 -m unittest discover -s tools"""

import tempfile
import unittest
from pathlib import Path

import check_book

CONFIG = {"prefix": "TST", "stages": ["基础", "进阶"]}


def article(**over):
    parts = {
        "head": "# TST-02｜基础｜排队论给控制器的约束：利特尔定律、利用率拐点与滞后信号",
        "callout": "> 🎯 **这篇文档解决什么问题**：示例。\n>\n> 使用方式：示例。",
        "lead": "## 导读 · 先给结论\n\n"
        + "".join(f"- 结论[[{i}]](https://example.org/{i})\n" for i in range(1, 16)),
        "figs": "".join(
            f"![图 {i}](assets/02-queueing/fig-{i:02d}.svg)\n\n" for i in range(1, 9)
        ),
        "pad": "正文。" * 7200,
        "sections": "## 第 3 章 · 逐分钟全栈时间线\n\n时间线内容。\n\n## 第 5 章 · 反事实推演\n\n"
        + "参见 [NET-11](https://zyaochen.github.io/sre-network/11-internet-bgp-anycast/) "
        + "与 [PLT-08](https://zyaochen.github.io/sre-platform/08-break-glass-emergency-delivery/)。",
        "runbook": "## 第 8 章 · Runbook：排查长事务与死锁\n\n"
        + "".join(f"- [ ] 第 {i} 步\n" for i in range(1, 9)),
        "refs": "## 参考文献\n\n"
        + "".join(
            f"[{i}] 作者. 标题 (2024) [https://example.org/{i}](https://example.org/{i})\n\n"
            for i in range(1, 16)
        ),
        "foot": "---\n\n上一篇：[TST-01](./01-feedback-loop-anatomy.md) · [目录](./README.md)",
    }
    parts.update(over)
    order = (
        "head",
        "callout",
        "lead",
        "figs",
        "pad",
        "sections",
        "runbook",
        "refs",
        "foot",
    )
    return "\n\n".join(parts[k] for k in order) + "\n"


class CheckBookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        book = Path(self.tmp.name) / "book"
        figs = Path(self.tmp.name) / "figures"
        (book / "assets" / "02-queueing").mkdir(parents=True)
        (figs / "02-queueing").mkdir(parents=True)
        for i in range(1, 9):
            (book / "assets" / "02-queueing" / f"fig-{i:02d}.svg").write_text("<svg/>")
            (figs / "02-queueing" / f"{i:02d}.json").write_text(
                f'{{"title": "图 {i}"}}', encoding="utf-8"
            )
        (book / "01-feedback-loop-anatomy.md").write_text("x")
        (book / "README.md").write_text("x")
        self.book = book
        self.labs_tla = Path(self.tmp.name) / "labs" / "tla"
        self.labs_tla.mkdir(parents=True)
        self.saved_book = check_book.BOOK
        self.saved_figs = check_book.FIGURES
        self.saved_labs = check_book.LABS_TLA
        check_book.BOOK = book
        check_book.FIGURES = figs
        check_book.LABS_TLA = self.labs_tla
        check_book.configure(CONFIG)

    def tearDown(self):
        check_book.BOOK = self.saved_book
        check_book.FIGURES = self.saved_figs
        check_book.LABS_TLA = self.saved_labs
        self.tmp.cleanup()

    def run_check(self, text):
        p = self.book / "02-queueing.md"
        p.write_text(text, encoding="utf-8")
        return check_book.check_article(p)

    def test_valid_article_passes(self):
        errors, _ = self.run_check(article())
        self.assertEqual(errors, [])

    def test_clean_opening_without_template_shell_passes(self):
        errors, _ = self.run_check(
            article(
                callout="> 队列利用率超过拐点后，尾延迟会先于均值恶化。",
                lead="## 核心结论\n\n"
                + "".join(
                    f"- 结论[[{i}]](https://example.org/{i})\n" for i in range(1, 16)
                ),
            )
        )
        self.assertEqual(errors, [])

    def test_missing_opening_lead_or_conclusion_fails(self):
        errors, _ = self.run_check(article(callout="没有引言。", lead="## 正文\n\n"))
        self.assertTrue(any("missing opening blockquote lead" in e for e in errors))
        self.assertTrue(any("missing ## 核心结论" in e for e in errors))

    def test_stages_come_from_config_plus_index(self):
        self.assertEqual(check_book.STAGES, {"基础", "进阶", "索引"})
        for stage in check_book.STAGES:
            errors, _ = self.run_check(article(head=f"# TST-02｜{stage}｜标题"))
            self.assertEqual(errors, [])
        errors, _ = self.run_check(article(head="# TST-02｜别的阶段｜标题"))
        self.assertTrue(any("unknown stage" in e for e in errors))

    def test_prefix_comes_from_config(self):
        errors, _ = self.run_check(article(head="# CTL-02｜基础｜标题"))
        self.assertTrue(any('"# TST-NN｜stage｜title"' in e for e in errors))

    def test_thresholds_come_from_config(self):
        check_book.configure({**CONFIG, "min_refs": 20, "min_figs": 9})
        errors, _ = self.run_check(article())
        self.assertTrue(any("15 references, need at least 20" in e for e in errors))
        self.assertTrue(any("8 figures, need at least 9" in e for e in errors))

    def test_zero_min_runbook_items_skips_runbook_requirement(self):
        check_book.configure({**CONFIG, "min_runbook_items": 0})
        errors, _ = self.run_check(
            article(runbook="## 第 8 章 · 反事实推演\n\n推演正文。")
        )
        self.assertEqual(errors, [])

    def test_config_rejects_unknown_and_missing_keys(self):
        with self.assertRaises(ValueError):
            check_book.configure({**CONFIG, "min_ref": 3})
        with self.assertRaises(ValueError):
            check_book.configure({"stages": ["基础"]})

    def test_unresolved_link_is_warning_for_single_files(self):
        foot = "---\n\n下一篇：[TST-03](./03-later.md) · [目录](./README.md)"
        p = self.book / "02-queueing.md"
        p.write_text(article(foot=foot), encoding="utf-8")
        errors, warns = check_book.check_article(p, strict_links=False)
        self.assertEqual(errors, [])
        self.assertTrue(any("03-later.md does not resolve" in w for w in warns))
        errors, _ = check_book.check_article(p, strict_links=True)
        self.assertTrue(any("03-later.md does not resolve" in e for e in errors))

    def test_index_heading_must_be_00_and_index_stage(self):
        p = self.book / "README.md"
        p.write_text("# TST-01｜基础｜总览\n", encoding="utf-8")
        errors, _ = check_book.check_index(p)
        self.assertTrue(any("TST-00｜索引" in e for e in errors))
        p.write_text("# TST-00｜索引｜总览\n", encoding="utf-8")
        self.assertEqual(check_book.check_index(p), ([], []))

    def test_citation_mismatch_and_uncited_reference(self):
        lead = "## 导读\n\n- 结论[[1]](https://example.org/other)\n"
        errors, _ = self.run_check(article(lead=lead))
        self.assertTrue(any("[[1]] links to" in e for e in errors))
        self.assertTrue(any("reference [2] is never cited" in e for e in errors))

    def test_missing_and_unused_figures_and_caption_mismatch(self):
        figs = "![错误标题](assets/02-queueing/fig-01.svg)\n![图](assets/02-queueing/fig-99.svg)\n"
        errors, _ = self.run_check(article(figs=figs))
        self.assertTrue(any("!= spec title" in e for e in errors))
        self.assertTrue(any("fig-99.svg does not exist" in e for e in errors))
        self.assertTrue(any("fig-02.svg is not used" in e for e in errors))

    def test_banned_terms_ledger_and_stock_phrases(self):
        pad = "正文。" * 7200 + "我们公司的内网文档。回到主线。一本账、算账与记账。"
        errors, _ = self.run_check(article(pad=pad))
        self.assertTrue(any("我们公司" in e for e in errors))
        self.assertTrue(any("内网" in e for e in errors))
        self.assertTrue(any("回到主线" in e for e in errors))
        self.assertEqual(sum("ledger metaphor" in e for e in errors), 3)

    def test_allowed_ledger_words_pass(self):
        pad = (
            "正文。" * 7200
            + "云厂商账单里的实例费，跨机房实时对账、转账事务与核心账务账户账号。"
        )
        errors, _ = self.run_check(article(pad=pad))
        self.assertEqual(errors, [])

    def test_banned_terms_inside_code_are_ignored(self):
        errors, _ = self.run_check(article(pad="正文。" * 7200 + "\n```\n内网\n```\n"))
        self.assertEqual(errors, [])

    def test_runbook_needs_checklist(self):
        errors, _ = self.run_check(
            article(runbook="## 第 8 章 · Runbook\n\n- 只有一条\n")
        )
        self.assertTrue(any("Runbook has 0" in e for e in errors))

    def test_heading_number_must_match_file(self):
        errors, _ = self.run_check(article(head="# TST-03｜基础｜错号"))
        self.assertTrue(any("does not match file name" in e for e in errors))

    def test_inline_math_needs_backticks(self):
        pad = (
            "正文。" * 7200 + "\n\n乘积 $0.999^{10}$ 约 99%。\n\n合法 $`0.99^{100}`$。"
        )
        errors, _ = self.run_check(article(pad=pad))
        self.assertEqual(sum("inline math" in e for e in errors), 1)

    def test_inline_bold_exclamation_and_home_path(self):
        bold = "".join(f"第 {i} 句**强调**。" for i in range(4))
        pad = "正文。" * 7200 + "\n\n" + bold + "\n\n- **条目开头**可以加粗。\n\n真快！"
        pad += "\n\n```\n$ python3 /Users/someone/x/tools/arith.py\n```\n"
        errors, _ = self.run_check(article(pad=pad))
        self.assertTrue(any("4 inline bold spans" in e for e in errors))
        self.assertTrue(any("exclamation mark" in e for e in errors))
        self.assertTrue(any("absolute home path" in e for e in errors))

    def test_three_inline_bold_spans_pass(self):
        pad = (
            "正文。" * 7200 + "\n\n" + "".join(f"第 {i} 句**强调**。" for i in range(3))
        )
        errors, _ = self.run_check(article(pad=pad))
        self.assertEqual(errors, [])

    def test_thin_article(self):
        errors, _ = self.run_check(article(pad="短。"))
        self.assertTrue(any("characters, need at least" in e for e in errors))

    def test_ver_genre_checks(self):
        ver_cfg = {
            "prefix": "VER",
            "stages": ["形式化状态机", "离散事件仿真", "跨层验证落地"],
            "min_runbook_items": 0,
        }
        check_book.configure(ver_cfg)
        (self.labs_tla / "LeaseFencing.tla").write_text(
            "---- MODULE LeaseFencing ----\n====\n", encoding="utf-8"
        )
        three_links = (
            "参见 [NET-11](https://zyaochen.github.io/sre-network/11-internet-bgp-anycast/)、"
            "[PM-04](https://zyaochen.github.io/outage-anatomy/04-example/)、"
            "[DRL-02](https://zyaochen.github.io/sre-review-drills/02-example/) 与 "
            "[DA-05](https://zyaochen.github.io/distributed-algorithms/05-example/)。"
        )
        # Valid TLA+ chapter passes
        errors, _ = self.run_check(
            article(
                head="# VER-02｜形式化状态机｜租约与 Fencing Token",
                sections="## 第 2 章 · 模型\n\n规约位于 `labs/tla/LeaseFencing.tla`。\n\n"
                + three_links,
                runbook="## 第 4 章 · 落地边界\n\n正文。",
            )
        )
        self.assertEqual(errors, [])

        # Valid DES chapter passes (and --verify-all is ignored)
        errors_sim, _ = self.run_check(
            article(
                head="# VER-02｜离散事件仿真｜重试风暴仿真",
                sections="## 第 2 章 · 仿真\n\n```bash\npython3 tools/sim.py retry_storm\n"
                "python3 tools/sim.py --verify-all\n```\n\n" + three_links,
                runbook="## 第 4 章 · 落地边界\n\n正文。",
            )
        )
        self.assertEqual(errors_sim, [])

        # Missing TLA file and unknown simulator subcommand fail
        errors_bad, _ = self.run_check(
            article(
                head="# VER-02｜跨层验证落地｜错误引用",
                sections="## 第 2 章 · 校验\n\n`labs/tla/DoesNotExist.tla` 与 "
                "`python3 tools/sim.py bogus_sim`。\n\n"
                "仅 1 条 [NET-11](https://zyaochen.github.io/sre-network/11-internet-bgp-anycast/)。",
                runbook="## 第 4 章 · 落地边界\n\n正文。",
            )
        )
        self.assertTrue(any("DoesNotExist.tla does not exist" in e for e in errors_bad))
        self.assertTrue(any("bogus_sim is not in SIMULATORS" in e for e in errors_bad))
        self.assertTrue(
            any(
                "at least 1 real labs/tla/*.tla or tools/sim.py" in e
                for e in errors_bad
            )
        )
        self.assertTrue(any("only 1 unique cross-book links" in e for e in errors_bad))

        # Only --verify-all does not count as a simulator artifact
        errors_only_flag, _ = self.run_check(
            article(
                head="# VER-02｜离散事件仿真｜仅有验证参数",
                sections="## 第 2 章\n\n`python3 tools/sim.py --verify-all`\n\n"
                + three_links,
                runbook="## 第 4 章 · 落地边界\n\n正文。",
            )
        )
        self.assertTrue(
            any(
                "at least 1 real labs/tla/*.tla or tools/sim.py" in e
                for e in errors_only_flag
            )
        )
        self.assertFalse(any("not in SIMULATORS" in e for e in errors_only_flag))

        # Duplicate cross-book URLs count only once
        dup_links = (
            "[A](https://zyaochen.github.io/sre-network/01/) "
            "[B](https://zyaochen.github.io/sre-network/01/) "
            "[C](https://zyaochen.github.io/outage-anatomy/02/)"
        )
        errors_dup, _ = self.run_check(
            article(
                head="# VER-02｜形式化状态机｜重复链接",
                sections="## 第 2 章\n\n`labs/tla/LeaseFencing.tla`\n\n" + dup_links,
                runbook="## 第 4 章 · 落地边界\n\n正文。",
            )
        )
        self.assertTrue(any("only 2 unique cross-book links" in e for e in errors_dup))

        # Index stage skips VER body genre requirements
        errors_idx, _ = self.run_check(
            article(
                head="# VER-02｜索引｜总表",
                sections="## 总表\n\n无任何载体和跨书链接。",
                runbook="## 附表\n\n内容。",
            )
        )
        self.assertEqual(errors_idx, [])

    def test_reference_must_use_self_link_and_blank_lines(self):
        refs = (
            "## 参考文献\n\n"
            "[1] 作者. 标题 (https://example.org/1)\n"
            "[2] 作者. 标题 [原文](https://example.org/2)\n"
            + "".join(
                f"[{i}] 作者. 标题 [https://example.org/{i}](https://example.org/{i})\n\n"
                for i in range(3, 16)
            )
        )
        errors, _ = self.run_check(article(refs=refs))
        self.assertTrue(
            any("reference [1] must end with [url](url)" in e for e in errors)
        )
        self.assertTrue(
            any("reference [2] must end with [url](url)" in e for e in errors)
        )
        self.assertTrue(any("lacks blank line" in e for e in errors))

    def test_citations_must_follow_first_appearance_order(self):
        lead = (
            "## 导读 · 先给结论\n\n"
            "- 结论[[2]](https://example.org/2)\n"
            "- 结论[[1]](https://example.org/1)\n"
            + "".join(f"- 结论[[{i}]](https://example.org/{i})\n" for i in range(3, 16))
        )
        errors, _ = self.run_check(article(lead=lead))
        self.assertTrue(any("order of first appearance" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
