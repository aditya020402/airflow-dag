"""
YAML Compiler: converts a JSON DAGConfig into a strict YAML plan file.

The YAML is the declarative resolution plan — it is NOT code.
Airflow's static alert_executor DAG fetches this YAML from S3 and executes it
through the typed operator registry.  GitLab CI validates it before upload.

YAML DSL schema
───────────────
id:       string   — unique plan ID (= dag_id from DAGConfig)
version:  integer  — always 1 for this schema generation
alert_id: string   — optional alert UUID for traceability
steps:
  - id:         string   — unique step identifier
    operator:   string   — operator_id from OPERATOR_REGISTRY
    params:     object   — operator parameters
    timeout:    integer  — seconds (default 300)
    retry:      integer  — max retries (default 1)
    depends_on: [string] — list of step ids (empty = sequential after previous)
"""
from __future__ import annotations

import yaml
from app.core.logging import logger


class YAMLCompiler:
    """
    Deterministic, AI-free compiler.
    Input:  dict matching app.schemas.resolution.DAGConfig
    Output: YAML string ready to be committed to GitLab
    """

    def compile(self, dag_config: dict, alert_id: str | None = None) -> str:
        """
        Compile a DAGConfig dict into a YAML plan string.
        Raises ValueError on structural problems so COMPILER_NODE can surface them.
        """
        dag_id = dag_config.get("dag_id")
        if not dag_id:
            raise ValueError("dag_config missing required field 'dag_id'")

        steps_raw = dag_config.get("steps", [])
        if not steps_raw:
            raise ValueError("dag_config has no steps")

        steps = []
        for step in steps_raw:
            op_id = step.get("operator_id")
            if not op_id:
                raise ValueError(f"Step '{step.get('step_id', '?')}' missing operator_id")

            # Strip null params — they are human-input placeholders not yet collected.
            raw_params = step.get("parameters") or {}
            params = {k: v for k, v in raw_params.items() if v is not None}

            compiled_step: dict = {
                "id": step.get("step_id", f"step_{len(steps) + 1}"),
                "operator": op_id,
                "params": params,
            }

            timeout = step.get("timeout_seconds", 300)
            if timeout != 300:
                compiled_step["timeout"] = timeout

            retry = step.get("retry_count", 1)
            if retry != 1:
                compiled_step["retry"] = retry

            depends_on = step.get("depends_on", [])
            if depends_on:
                compiled_step["depends_on"] = depends_on

            steps.append(compiled_step)

        plan: dict = {
            "id": dag_id,
            "version": 1,
            "steps": steps,
        }
        if alert_id:
            plan["alert_id"] = alert_id

        yaml_str = yaml.dump(
            plan,
            sort_keys=False,
            default_flow_style=False,
            allow_unicode=True,
            width=120,
        )

        logger.info("yaml_compiled", dag_id=dag_id, step_count=len(steps))
        return yaml_str
