import logging

import pytest

from src.orchestrator.workflow import (
    ParameterAliasError,
    StepStatus,
    Workflow,
    WorkflowManager,
    WorkflowParameter,
)


def test_create_workflow_rejects_duplicate_parameter_aliases():
    manager = WorkflowManager()

    with pytest.raises(ParameterAliasError):
        manager.create_workflow(
            "duplicate-aliases",
            parameters=[
                WorkflowParameter("source", aliases=["owner"]),
                WorkflowParameter("assignee", aliases=["OWNER"]),
            ],
        )

    assert manager.list_workflows() == []


def test_input_binding_rejects_duplicate_aliases_without_state_change():
    workflow = Workflow(
        "input-binding",
        parameters=[WorkflowParameter("owner", aliases=["assignee"])],
    )
    workflow.status = StepStatus.RUNNING

    with pytest.raises(ParameterAliasError):
        workflow.bind_inputs({"owner": "alice", "ASSIGNEE": "bob"})

    assert workflow.status == StepStatus.RUNNING
    assert workflow.resolve_input_alias("assignee") == "owner"


def test_parameter_rejects_duplicate_aliases_within_same_parameter():
    workflow = Workflow("duplicate-local-alias")

    with pytest.raises(ParameterAliasError):
        workflow.add_parameter(WorkflowParameter("owner", aliases=["OWNER"]))

    assert workflow.parameters == []


def test_duplicate_alias_rejection_is_sanitized(caplog):
    workflow = Workflow(
        "sanitized",
        parameters=[WorkflowParameter("token", aliases=["safe"])],
    )

    with caplog.at_level(logging.WARNING, logger="src.orchestrator.workflow"):
        with pytest.raises(ParameterAliasError):
            workflow.add_parameter(
                WorkflowParameter(
                    "secret_value",
                    aliases=["safe", "do-not-log-this-secret"],
                ),
            )

    log_output = caplog.text
    assert "do-not-log-this-secret" not in log_output
    assert "secret_value" not in log_output
    assert workflow.audit_records[-1]["reason"] == "duplicate_alias"
    assert "alias" not in workflow.audit_records[-1]
