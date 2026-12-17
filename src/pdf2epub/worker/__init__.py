"""
Long-lived conversion worker for user interfaces.

A UI starts `pdf2epub-worker [--device cpu|cuda|mps]` once and talks to it
with JSON-RPC 2.0 over stdin/stdout, one message per line. Models stay loaded
between jobs; jobs run one at a time in submission order.

Requests:      initialize, convert, cancel, listJobs, releaseModels, shutdown
Notifications: job/started, job/progress, job/finished, job/failed,
               job/cancelled, log

See protocol.py for the parameters and payloads, server.py for the threads.
"""
