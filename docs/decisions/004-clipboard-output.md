# Copy published outputs after compilation

The CLI `--copy` flag packages published outputs as a single XML document for pasting into an AI assistant.

Use the completed manifest to select output paths, then read the rendered files from the selected output directory. This includes unchanged cached outputs and explicitly published file blocks while excluding private artifacts, stale files and manifests. Copying only `CompileResult.compiled` would omit cached documents; walking the output directory would include unrelated files.

Serialize paths and content with the standard XML serializer so document boundaries remain unambiguous when generated content contains markup. Sort paths for stable output and copy only once after successful compilation and cleanup.

Use Pyperclip for platform clipboard access rather than maintaining OS-specific command detection. Clipboard failures are CLI errors after compilation; they do not roll back generated files. Tests replace the clipboard function and do not read or overwrite a user's clipboard.
