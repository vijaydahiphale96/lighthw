#!/bin/sh
# Root is read-only; the only writable scratch space is the /scratch tmpfs.
mkdir -p /scratch/home /scratch/tmp /scratch/mpl 2>/dev/null
exec "$@"
