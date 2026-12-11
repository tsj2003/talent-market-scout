# Dependency and license inventory

The assessment requires LangGraph and LangChain tool calling. The project uses the pinned framework distributions and their stock dependency graph from [uv.lock](./uv.lock). The audit compared the locked no-dev dependency export with the installed CPython 3.12.13 wheel metadata on macOS arm64. The lock includes 41 distributions installed on that host and one additional Emscripten-only dependency. The application source does not vendor these packages. [Package notices](./licenses/third-party/)

## Assessment dependency scope

The four direct packages are MIT licensed. Their dependency graph includes required BSD, MPL, and PSF grants outside the parent project's MIT and Apache-2.0 allowlist. The exact versions below document the scope of this deviation for the assessment. MPL-2.0 remains mandatory for `certifi` and for the MPL-covered portion of `meteorjson`. Keep the supplied license and attribution notices and review the deployment artifact before applying the parent project's production license gate. No AGPL grant was found in the installed wheel metadata.

## Locked Python runtime

| Distribution | Version | License in installed metadata or referenced release |
| --- | --- | --- |
| aiosqlite | 0.22.1 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| certifi | 2026.11.20 | **MPL-2.0** |
| charset-normalizer | 3.5.3 | MIT |
| distro | 1.9.0 | Apache-2.0 |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | **BSD-3-Clause** |
| httpcore2 | 2.18.1 | **BSD-3-Clause** |
| httpx | 0.29.0 | **BSD-3-Clause** |
| httpx2 | 2.18.1 | **BSD-3-Clause** |
| httpx2-jsfetch | 1.0 | **BSD-3-Clause**, Emscripten only |
| idna | 3.22 | **BSD-3-Clause** |
| jsonpatch | 1.48 | **BSD-3-Clause** |
| jsonpointer | 3.12 | **BSD-3-Clause** |
| langchain-core | 1.9.4 | MIT, direct |
| langchain-protocol | 0.0.22 | MIT |
| langgraph | 1.3.2 | MIT, direct |
| langgraph-checkpoint | 4.3.2 | MIT |
| langgraph-checkpoint-sqlite | 3.2.0 | MIT, direct |
| langgraph-prebuilt | 1.1.3 | MIT |
| langgraph-sdk | 0.4.16 | MIT |
| langsmith | 0.16.12 | MIT |
| meteorjson | 3.13.0 | **MPL-2.0** AND (Apache-2.0 OR MIT). Select MIT for the alternative grant. |
| ormsgpack | 1.13.1 | Apache-2.0 OR MIT. Select MIT. |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause. Select Apache-2.0. |
| pydantic | 2.14.4 | MIT, direct |
| pydantic-core | 2.50.5 | MIT |
| PyYAML | 6.0.4 | MIT |
| requests | 2.34.2 | Apache-2.0 |
| requests-toolbelt | 1.0.0 | Apache-2.0 |
| sniffio | 1.3.1 | MIT OR Apache-2.0. Select MIT. |
| sqlite-vec | 0.1.9 | MIT and Apache-2.0 notices from the pinned release |
| tenacity | 9.2.1 | Apache-2.0 |
| truststore | 0.10.5 | MIT |
| typing-extensions | 4.16.0 | **PSF-2.0** |
| typing-inspection | 0.4.5 | MIT |
| urllib3 | 2.8.0 | MIT |
| uuid-utils | 0.20.0 | **BSD-3-Clause** |
| websockets | 17.4 | **BSD-3-Clause** |
| xxhash | 4.1.0 | **BSD-2-Clause** |
| zstandard | 0.26.0 | **BSD-3-Clause** |

`langsmith` is a required framework dependency. The CLI disables tracing and uses direct loopback HTTP for Ollama. Runtime egress restrictions are described in the README. The SQLite vector dependency is brought in by the SQLite checkpoint package. Its macOS wheel omits the license files. The preserved notices are from the release tag for that distribution. [sqlite-vec v0.1.9 source](https://github.com/asg017/sqlite-vec/tree/e9f598abfa0c06b328d8fe5da9c3760cce74be10)

## Native and host components

- The runtime table records the Python distributions' declared licenses. The verified source archives and Rust locks also identify terms outside MIT and Apache-2.0. These include **Unicode-3.0**, **Unicode-DFS-2016**, **Zlib**, **BSD-2-Clause**, **BSD-3-Clause**, **Apache-2.0 WITH LLVM-exception**, and **BSL-1.0** (Boost Software License) in the source inventories below. Treat source package metadata as inclusive of build-time and platform-specific code. A binary distributor should review its actual target artifact and satisfy applicable source-offer obligations. [Native source inventory](./licenses/third-party/native-source/README.md)
- Python and SQLite are host prerequisites. The audited environment used CPython 3.12.13, SQLite 3.53.4, and OpenSSL 3.6.3. CPython ships under the PSF license with historical grants, SQLite core is public domain, and OpenSSL 3 uses Apache-2.0. See the host distributions for their full notices. [Python licensing](https://docs.python.org/3.12/license.html) · [SQLite copyright](https://sqlite.org/copyright.html) · [OpenSSL license](https://openssl-library.org/source/license/)
- Ollama 0.32.13 was installed separately as the local inference service. The engine's top-level MIT notice is preserved. Ollama's own build and operating system dependencies follow its distribution terms. [Ollama v0.32.13](https://github.com/ollama/ollama/tree/0f25c31bd53b64dc3fcc8fce0bde954159a67a58)
- The configured `qwen3:4b` tag refers to Ollama's Qwen3 4B distribution. Qwen's upstream model card and license identify `Qwen/Qwen3-4B` as Apache-2.0 at revision `1cfa9a7208912126459214e8b04321603b3df60c`. The staged Q4_K_M artifact used for verification had manifest digest `sha256:359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7`, as reported by Ollama. Model weights and tokenizers are supplied separately. [Qwen model card](https://huggingface.co/Qwen/Qwen3-4B/tree/1cfa9a7208912126459214e8b04321603b3df60c) · [Ollama model tag](https://ollama.com/library/qwen3:4b)

## Development and verification

The `dev` group contains mypy, Playwright, pytest, and Ruff plus their locked dependencies. Browser binaries are provisioned separately by Playwright. These packages are used for development checks. Runtime provisioning uses `uv sync --locked --no-dev`. To reproduce the Python runtime inventory, run `uv export --locked --no-dev --no-hashes --no-emit-project` and compare its pins with each installed distribution's metadata and `License-File` records. Public Ashby data is evaluated as source evidence. Its terms remain separate from the software and model licenses. [Ashby Job Posting API](https://developers.ashbyhq.com/docs/public-job-posting-api)
