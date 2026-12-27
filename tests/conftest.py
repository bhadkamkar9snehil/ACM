"""Test processes run one per core, so each may use one BLAS thread. The cap
must be set before numpy is imported (CLAUDE.md, mistake #44)."""

from hardware import set_thread_caps

set_thread_caps(1)
