"""Host-side fixed task initialization tests."""

import unittest

from agentscope.state import AgentState, Task
from apps.auto_weekly5.task_plan import (
    PLAN_VERSION,
    TaskPlanConflict,
    initialize_fixed_tasks,
)


def index(prefix):
    return [
        {"专题": f"{prefix}{number}", "文件": f"{number:02}.json"}
        for number in range(1, 6)
    ]


class TaskPlanTests(unittest.TestCase):
    def test_initializes_exact_plan_and_dependencies_once(self):
        state = AgentState(session_id="test")
        skill_dir = "/workspace/skills/auto-weekly-report-v3-online"
        self.assertTrue(
            initialize_fixed_tasks(
                state,
                index("03-"),
                index("05-"),
                skill_dir,
            )
        )
        tasks = state.tasks_context.tasks
        self.assertEqual([task.id for task in tasks], [str(i) for i in range(1, 17)])
        self.assertTrue(
            all(task.metadata["plan_version"] == PLAN_VERSION for task in tasks)
        )
        self.assertEqual(tasks[0].blocks, ["2", "3", "4", "5", "6", "15"])
        self.assertEqual(tasks[6].blocked_by, ["2", "3", "4", "5", "6"])
        self.assertEqual(tasks[7].blocks, ["9", "10", "11", "12", "13", "15"])
        self.assertIn("01.json", tasks[1].description)
        self.assertIn("report/analysis/05/05.json", tasks[12].description)
        self.assertIn("report/prepared/SQL聚合分析/02.json", tasks[0].description)
        self.assertIn("report/prepared/SQL聚合分析/03.json", tasks[6].description)
        self.assertNotIn("SQL聚合分析", tasks[7].description)
        self.assertNotIn("SQL聚合分析", tasks[14].description)
        self.assertNotIn("SQL聚合分析", tasks[15].description)
        self.assertTrue(
            all(
                task.metadata["sql_analysis_timing"] == "chapter_task" for task in tasks
            )
        )
        self.assertIn(
            f"{skill_dir}/prompts/00-通用规则.md",
            tasks[0].description,
        )
        common = f"{skill_dir}/prompts/00-通用规则.md"
        self.assertTrue(all(common in task.description for task in tasks))
        prompt_by_task = {
            **{task_id: "03-用户洞察.md" for task_id in range(2, 8)},
            **{task_id: "05-话术质量.md" for task_id in range(9, 15)},
            1: "02-标签统计分析.md",
            8: "04-通话转化漏斗.md",
            15: "01-经营总览.md",
            16: "06-决策建议.md",
        }
        for task_id, prompt in prompt_by_task.items():
            self.assertIn(
                f"{skill_dir}/prompts/{prompt}",
                tasks[task_id - 1].description,
            )
        html_spec = f"{skill_dir}/prompts/HTML展示规范.md"
        self.assertTrue(all(html_spec not in task.description for task in tasks[:15]))
        self.assertIn(html_spec, tasks[15].description)
        for task_id, chapter in (
            (1, "02"),
            (7, "03"),
            (8, "04"),
            (14, "05"),
            (15, "01"),
        ):
            task = tasks[task_id - 1]
            self.assertIn(
                f"build-chapter --run-dir report --chapter chapters/{chapter}.md",
                task.description,
            )
            self.assertIn(
                f"report/html/chapters/{chapter}.html", task.metadata["outputs"]
            )
            self.assertIn("references/markdown-contract.md", task.description)
            self.assertIn("references/chart-design-guide.md", task.description)
        chart_inputs = {
            15: ["01/call-direction.json"],
            1: ["02/tag-coverage.json"],
            7: [
                "03/customer-intent.json",
                "03/wechat-intent.json",
                "03/time-intent.json",
            ],
            8: ["04/call-funnel.json"],
            14: ["05/duration-intent.json", "05/keyword-intent.json"],
            16: ["06/touch-intent.json"],
        }
        for task_id, inputs in chart_inputs.items():
            description = tasks[task_id - 1].description
            for relative in inputs:
                self.assertIn(f"report/prepared/章节图表/{relative}", description)
            self.assertIn("原样写入`chart-data`", description)
            self.assertIn("不得自行新增、替换或跨章复用图表", description)
        all_descriptions = "\n".join(task.description for task in tasks)
        for chart_id in (
            "call-direction.json",
            "tag-coverage.json",
            "customer-intent.json",
            "wechat-intent.json",
            "time-intent.json",
            "call-funnel.json",
            "duration-intent.json",
            "keyword-intent.json",
            "touch-intent.json",
        ):
            self.assertEqual(all_descriptions.count(chart_id), 1)
        final = tasks[15]
        self.assertIn(
            "build-chapter --run-dir report --chapter chapters/06.md",
            final.description,
        )
        self.assertIn("build-report --run-dir report", final.description)
        self.assertIn("validate-report --run-dir report", final.description)
        self.assertNotIn(" render --run-dir report", final.description)
        self.assertEqual(
            final.metadata["outputs"],
            [
                "report/chapters/06.md",
                "report/html/chapters/06.html",
                "report/report.md",
                "report/report.html",
                "report/html/validation.json",
            ],
        )
        before = [task.model_dump() for task in tasks]
        self.assertFalse(
            initialize_fixed_tasks(
                state,
                index("03-"),
                index("05-"),
                skill_dir,
            )
        )
        self.assertEqual([task.model_dump() for task in tasks], before)

    def test_refuses_partial_or_foreign_plan(self):
        state = AgentState(session_id="test")
        state.tasks_context.tasks = [
            Task(id="1", subject="foreign", description="wrong", metadata={})
        ]
        with self.assertRaises(TaskPlanConflict):
            initialize_fixed_tasks(
                state,
                index("03-"),
                index("05-"),
                "/workspace/skill",
            )

    def test_refuses_v2_plan_without_migration(self):
        state = AgentState(session_id="legacy")
        tasks = [
            Task(
                id=str(number),
                subject="legacy",
                description="legacy",
                metadata={"plan_version": "auto-weekly-report-v2-host-1"},
            )
            for number in range(1, 17)
        ]
        state.tasks_context.tasks = tasks
        with self.assertRaises(TaskPlanConflict):
            initialize_fixed_tasks(
                state,
                index("03-"),
                index("05-"),
                "/workspace/skill",
            )


if __name__ == "__main__":
    unittest.main()
