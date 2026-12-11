"""Tiny maths helpers used as the context-diet benchmark fixture."""


def add(a, b):
    return a + b


def mean(xs):
    return sum(xs) / len(xs)


def median(xs):
    s = sorted(xs)
    return s[len(s) // 2]
