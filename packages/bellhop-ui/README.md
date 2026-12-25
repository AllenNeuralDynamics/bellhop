# Bellhop UI

From the repository root, run `just ui` for Reflex development mode or `just run`
to export the frontend and run it with Bellhop. Install Bun before exporting.

The exported frontend and backend must use the same Reflex version. After
changing Python dependencies, run `just export_ui` before launching Bellhop
directly. For the packaged executable, run `just build` instead; rebuilding only
the source frontend does not update an existing executable.

A stale frontend can cause `No token provided in connection` and
`Received event ... with no associated token` messages. Startup validates the
exported version to catch this mismatch. After rebuilding, reload the browser
page to load the new JavaScript.