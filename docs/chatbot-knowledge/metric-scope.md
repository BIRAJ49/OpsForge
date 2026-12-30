---
title: What metrics prove and what they do not
domain: monitoring
---
CPU, memory and restarts describe the pods, not the experience of visitors. A pod can look healthy while every request fails. Missing measurements do not mean zero.

When something breaks, compare the time of the change in the graph with the last deployment and with the log of the same minutes. Two things at the same time are a hint, not a proof. Form one assumption, check it, then change one thing at a time.
