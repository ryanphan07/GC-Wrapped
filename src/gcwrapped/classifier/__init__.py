"""A classifier trained on the promoted LLM tagger's tags, scored on the hand labels (D144-D147).

Only `commands` is meant to be imported from outside, and only lazily: this package needs the
`classifier` dependency group (scikit-learn), which the Airflow and dashboard images do not install.
"""
