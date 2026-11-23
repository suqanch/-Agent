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
        skill_dir = "/workspace/skills/auto-weekly-report-v2"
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
        self.assertIn(
            f'python "{skill_dir}/scripts/workflow.py" render --run-dir report',
            tasks[15].description,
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

    def test_keeps_complete_host1_plan_without_migration(self):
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
        before = [task.model_dump() for task in tasks]
        self.assertFalse(
            initialize_fixed_tasks(
                state,
                index("03-"),
                index("05-"),
                "/workspace/skill",
            )
        )
        self.assertEqual([task.model_dump() for task in tasks], before)


if __name__ == "__main__":
    unittest.main()
