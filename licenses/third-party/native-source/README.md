# Supplemental native source notices

The pinned PyPI source archives for `meteorjson`, `ormsgpack`, `pydantic-core`, `uuid-utils`, `xxhash`, and `zstandard` were checked against the content hashes in `uv.lock`. The registry archives referenced from the Rust manifests for `ormsgpack`, `pydantic-core`, `uuid-utils`, and `zstandard` were checked against their Cargo lock checksums. The source inventory spans build tooling and target-specific code. Exact linkage depends on the wheel and host selected at installation.

| Release source | Terms outside MIT and Apache-2.0 in the reviewed archives |
| --- | --- |
| `meteorjson` | MPL-2.0 package terms. Vendored `encoding_rs` adds BSD-3-Clause. `xxhash-rust` uses the Boost Software License BSL-1.0. `target-lexicon` uses Apache-2.0 WITH LLVM-exception. `unicode-ident` requires Unicode-3.0 alongside a choice of MIT or Apache-2.0. See this release's `include/cargo` notices. |
| `ormsgpack` | `target-lexicon` uses Apache-2.0 WITH LLVM-exception. `unicode-ident` requires Unicode-3.0 alongside a choice of MIT or Apache-2.0. |
| `pydantic-core` | ICU4X crates and related Unicode utilities use Unicode-3.0. `unicode-ident` combines an MIT or Apache-2.0 choice with Unicode-DFS-2016 at the locked version. `foldhash` uses Zlib. `target-lexicon` uses Apache-2.0 WITH LLVM-exception. |
| `uuid-utils` | `sha1_smol` uses BSD-3-Clause. `target-lexicon` uses Apache-2.0 WITH LLVM-exception. `unicode-ident` adds Unicode-3.0. |
| `xxhash` | The wrapper and the bundled xxHash source use BSD-2-Clause. |
| `zstandard` | The wrapper and native Zstandard code use BSD-3-Clause. The Rust source lock includes `zstd-safe` with BSD-3-Clause, `zstd-sys` with BSD-3-Clause AND BSD-2-Clause, `target-lexicon` with Apache-2.0 WITH LLVM-exception, and `unicode-ident` with the Unicode-3.0 requirement. Select the BSD grant for Zstandard C code. |
| `idna` | Generated Unicode 18.0.0 data accompanies the BSD-3-Clause implementation. The corresponding Unicode permission notice is retained separately. |
| `PyYAML` | The macOS wheel's LibYAML 0.2.6 extension has a separate MIT notice. |

For `aho-corasick`, `memchr`, `r-efi`, `wasi`, `wit-bindgen-rt`, `zerocopy`, and `zerocopy-derive`, select the available MIT grant. Retaining copies of other shipped notices preserves upstream attribution and available license terms.
