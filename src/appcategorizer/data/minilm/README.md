all-MiniLM-L6-v2 (8-bit)
========================

This directory holds an 8-bit quantised copy of
https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2 (revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41),
by the sentence-transformers project, distributed under the Apache License 2.0
(see LICENSE in this directory).

Changes from the original: weight matrices are stored as int8 with one float32
scale per row; the pooler weights are removed. Built with tools/build_model.py.
