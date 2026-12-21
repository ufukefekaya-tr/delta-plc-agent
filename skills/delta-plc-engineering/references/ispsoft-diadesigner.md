# ISPSoft and normal DIADesigner

AS and DVP are controller families; ISPSoft and normal DIADesigner are separate
toolchains. Use exact model/toolchain resolution and project metadata together.
Normal DIADesigner is not DIADesigner-AX.

## Choose by requested result and inputs

Resolve the exact CPU with `target.resolve` and toolchain `ispsoft`. Omit
the operation filter. Read `capabilities.list` for the selected adapter.
The list can include DVP entries for an AS target. Check model restrictions
and actual project metadata before choosing an operation. An unavailable
`project.create` or `project.build` does not disable file transformations.

| Requested result | Operation inside `adapter.invoke` | Inputs and limits |
|---|---|---|
| Identify a project or find a POU | `isp.inspect` | `input_path`. Check the CPU, format, code page and POU names and languages. |
| Replace code or local declarations in one existing ST POU | `isp.patch_st` | `input_path`, new `output_path`, exact unique `pou_name`, and one or both of `code_path` and `variables_path`. Supply UTF-8 files. This operation cannot add a POU. |
| Edit supported source sections outside that one POU | `isp.unpack` then `isp.pack` | Unpack `input_path` into a fresh `output_dir`. Edit only the requested sections of `project-source.txt` in an authorized working copy. Preserve encoding, structure, `original.isp` and `manifest.json`. Pack with `input_dir` and a new `output_path`. For an existing complete export start at pack after checking the original and manifest. |
| Generate a DVP-SE project from a design | `dvp.generate_isp` | Only DVP12SE11R or DVP12SE11T. Require a compatible `template_path`, validated JSON `spec_path` and a new `output_path`. Check template hardware separately. Never use this route for AS or another DVP model. |
| Check an unchanged container | `isp.roundtrip` | `input_path` and new `output_path`. A roundtrip alone cannot satisfy a requested program change. |
| Convert IL or work with libraries | `dvp.il_to_mpu`, `dvp.mpu_to_il`, `isp.package_unpack`, `isp.package_pack` | These handle a program unit or a library. They do not deliver a complete .isp project. |

### Call the file adapter

1. Select the user's authorized source. Check SHA-256 before importing.
   `workspace.create` returns a workspace ID and context digest. It creates
   no native project. Import inputs with `workspace.import` using
   `workspace_id`, `source_path`, relative `destination` and `expected_sha256`.
2. Call `adapter.invoke` using the current `workspace_id` and
   `expected_context_digest`. Put the table operation in `operation` and its
   fields in `arguments`. Use workspace-relative paths, existing parent
   directories and unused output names. Never overwrite the source.
   The following example assumes inspection found exactly one ST POU named
   `Neutral` and both files have been imported. Replace the placeholders
   and names with actual returned values.

```json
{
  "workspace_id": "<current workspace_id>",
  "expected_context_digest": "<current context_digest>",
  "operation": "isp.patch_st",
  "arguments": {
    "input_path": "base.isp",
    "pou_name": "Neutral",
    "code_path": "change.st",
    "output_path": "candidate.isp"
  }
}
```

3. Check the returned result and read `evidence.read` with the workspace
   and evidence IDs. Reopen the output with `isp.inspect`. Compare its
   input SHA-256 with the writer's output SHA-256. Use `isp.unpack` into a
   second fresh directory to verify the requested edits, declarations and
   unchanged sections. Record the actual output path and source preservation.

### If no route fits

For a bare ST file or JSON, first look for a matching project, complete export
or compatible template among the authorized inputs. If none is available,
check for a separately connected, model-qualified exporter. Otherwise ask
for the specific missing input, such as a project for the exact CPU with a
named ST POU. Never rename text to .isp, manufacture a baseline, change CPU
or use a protected or incompatible source. If an operation fails, report
the exact operation, sanitized error and missing prerequisite. Reconcile
uncertain effects before retrying. Never silently substitute file creation
for an explicitly requested native compile or download.

## File and vendor evidence

For AS228P-A, file 1020 / format 3011, inspect the explicit source pointer.
Packing changed source emits a source-only file. Keep the original for
rollback and check the new source with isp.inspect and isp.unpack.

File operations return FILE_TRANSFORM with vendor_compile=false and
live_execution=false. Updating source while retaining a compiled prefix makes
that prefix stale. Opening, saving, repacking or a zero-error unused POU does not
prove that the changed called program compiled. A native build claim requires a
real called-POU syntax-negative followed by a corrected build on the same profile.

Separate AS engineering and native development layers may exist on a host.
Their 27/43 tool inventories are not part of the public eleven-tool core and do
not make every listed operation qualified. Do not depend on a private repository
or an existing machine source profile. If unavailable, report the exact missing
capability; never switch to a private launcher or project.

Reusable source-export/preflight/journal/build-comparison improvements are tracked
in separate integration goals. Native hardware companions, retained layout and
old/current binary equivalence require their own evidence. Preserve unsupported
operation and language restrictions for the exact IDE; do not invent FUNCTION
POU support in a profile that only supports PROGRAM and FB. Hardware configuration
follows the matching vendor IDE workflow, retaining its companion files.

An executed SDK experiment is not automatically main-IDE CompileAll, another
controller model, deployed byte identity, full retained ABI or physical acceptance.
