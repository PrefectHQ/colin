# Capture stdio server diagnostics per connection

MCP subprocesses inherit terminal stderr by default. Server startup messages and
logs can interrupt the compiler's live display even though stdout carries valid
protocol messages.

Use the configured server's transport and direct stdio stderr to a temporary
file owned by the provider lifespan. Keep the stream open through client cleanup,
then close it. On failure, append its final 4096 bytes to the contextual error.
Decode the tail with replacement if it starts inside a UTF-8 character.

This keeps diagnostic output available on failure without globally redirecting
Python streams, silencing unrelated application logs or retaining successful
server logs. Remote transports and protocol messages keep their normal behavior.
