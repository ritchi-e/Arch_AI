# Hybrid execution

A component with `execution_mode: real|hybrid` and an `adapter` block is **measured**, then
**simulated with its measurements** (measure-then-simulate):

1. The adapter deploys the component, or connects to it, and sends N real requests at bounded concurrency.
2. The measurements are summarised and labelled `measured`.
3. A derived architecture replaces the component's service-time distribution with an empirical
   one (`metadata.provenance = "measured-derived"`). For an LLM it sets the measured TTFT and decode rate.
4. The simulator then explores hypothetical load and capacity in virtual time.

The boundary is explicit. A real component is never also allocated simulated resources for the same
request. Measure a real service against stubs for any dependencies that stay simulated, or they are
counted twice.

| Adapter | Settings (`adapter` block) |
|---|---|
| `http` | `url`, `method`, `body`, `headers` (use `*_env` for tokens), `timeout_s` |
| `redis` | `host`, `port`, `password_env`, `value_bytes` |
| `postgres` | `dsn` (or `dsn_env`), `read_query`, `write_query` |
| `docker` | `image` (allow-listed), `container_port`, `cpus`, `memory`, `path` |
| `kubernetes` | `image` (allow-listed) or `existing_service`, `namespace` (allow-listed via `ARCHSIM_K8S_NAMESPACES`, default `archsim`), `container_port`, `cpu`, `memory`, `replicas`, `path`. Pods run non-root with a read-only root fs, no service-account token and all capabilities dropped; everything created is deleted on shutdown |
| `ray` | `base_url`, `route`, `method`, `payload`, `health_path`, `dashboard_url`, `api_key_env`. Measures an existing Ray Serve deployment; never submits code |
| `langgraph` | `url`, `assistant_id`, `input`, `api_key_env` |
| `vllm` | `base_url`, `model`, `api_key_env` (streams to measure TTFT/TPOT) |

Use the vLLM measurements to calibrate `decode_efficiency` and `prefill_mfu` on GPU server
components. They are recorded as `metadata.calibration_hint`.
