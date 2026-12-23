"""DAG structure tests. Run inside the built image: `docker run --rm <image>:test`."""

from datetime import timedelta
from itertools import pairwise
from pathlib import Path

import pytest
from airflow.models.dagbag import DagBag
from airflow.sdk import DAG

DAGS_DIR = Path(__file__).resolve().parents[1] / "dags"
ORDER = ["check_landing", "migrate", "ingest", "dbt_deps_and_build", "summarize"]


@pytest.fixture(scope="module")
def dagbag() -> DagBag:
    return DagBag(dag_folder=str(DAGS_DIR))


@pytest.fixture(scope="module")
def dag(dagbag: DagBag) -> DAG:
    # .dags is the in-memory parse result; get_dag() would query the (absent) metadata DB.
    return dagbag.dags["gcw_pipeline"]


def test_dags_import_without_errors(dagbag: DagBag) -> None:
    assert dagbag.import_errors == {}


def test_tasks_run_in_the_expected_order(dag: DAG) -> None:
    assert sorted(dag.task_ids) == sorted([*ORDER, "tag"])
    for upstream, downstream in pairwise(ORDER):
        assert dag.get_task(downstream).upstream_task_ids == {upstream}
    assert dag.get_task(ORDER[0]).upstream_task_ids == set()


def test_tag_is_an_optional_leaf_after_the_build_and_summarize_does_not_wait_for_it(
    dag: DAG,
) -> None:
    tag = dag.get_task("tag")
    assert tag.upstream_task_ids == {"dbt_deps_and_build"}
    assert tag.downstream_task_ids == set()
    assert dag.get_task("summarize").upstream_task_ids == {"dbt_deps_and_build"}


def test_schedule_and_run_settings(dag: DAG) -> None:
    assert dag.schedule == "@daily"
    assert dag.catchup is False
    assert dag.max_active_runs == 1


def test_every_task_retries_once(dag: DAG) -> None:
    assert {t.task_id: t.retries for t in dag.tasks} == dict.fromkeys([*ORDER, "tag"], 1)


def test_every_task_waits_thirty_seconds_before_its_retry(dag: DAG) -> None:
    expected = dict.fromkeys([*ORDER, "tag"], timedelta(seconds=30))
    assert {t.task_id: t.retry_delay for t in dag.tasks} == expected
