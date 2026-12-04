# Trained statistical styles

`style_xi.model` fits a fixed activity representation, retrieves individual
player-periods and describes K-Means groups. A lower distance means closer
measured activity. It does not measure ability, price or recruitment success.
The original comparison methods remain available in `style_xi.similarity`.

A player-period keeps the provider, competition, source season, stage, club and
player IDs, explicit inclusive dates and club-spell identifier. Names are display
labels. `style_xi.periods.make_period` creates the identifier; `search_periods`
supports accent-insensitive name and club search. A bare year produces available
season choices instead of guessing which football season it means.

## Fit and inference

Call `train_model(periods, training_ids=[...])` from operator tooling. Only those
explicit training rows determine means or median/IQR scales, constant dimensions,
family weights, PCA and cluster centres. Other catalog rows establish the explicit
inference scope; they do not enter the fit. Each represented activity family has
equal influence, divided between its active dimensions. Missing inputs remain
unavailable, including missing dimensions that were constant during training.

Feature contracts are source-specific. The current definitions cover the original
four activity rates, a six-rate candidate and an eight-feature event candidate.
Registration does not establish that a dataset or candidate passed its source or
model review. Shots including blocks and shots excluding blocks remain different
contracts. Unknown contracts and unsupported scopes are rejected.

`retrieve(model, periods, reference_id, filters=..., limit=20)` searches the
compatible pool. Filters apply before the result limit and never change the
transformation. Replacement retrieval excludes the same person, including other
club spells and verified cross-source identities. Age filters require explicitly
verified metadata. Unavailable inputs and unsupported observed positions produce
reasons, rather than fabricated values.

The default observed-position policy accepts stable Defender, Midfielder and
Forward labels. An explicitly reviewed source recipe can instead include the
literal `Outfield (mixed observations)` label through `eligible_positions`.
That label records known outfield observations; it does not infer a majority
position or permit unknown or goalkeeper observations. The exact allowed labels
remain in the frozen model and serving authorization.

`explain_pair` returns raw differences, scales, weights and squared contributions.
Those contributions add to squared Euclidean distance. Exact full-precision ties
share a rank; the stable identifier only orders their display. `project_period`
uses a training-fitted two-dimensional PCA projection. Retrieval still uses every
active feature.

## Groups

Training evaluates a bounded K range with repeated initializations, seed and
80% resample stability, silhouette, minimum group size and a maximum group
fraction. Defaults require at least 40 training periods, silhouette 0.08,
adjusted Rand stability 0.6, group size at least five or 2% of the population,
and no group larger than 80%. Smaller K wins within 0.01 silhouette.

If no candidate passes, groups are unavailable and retrieval can still work.
`cluster_groups` supplies centroid tendencies, members and representatives.
Descriptions refer to measured activity, not inferred tactical roles. The normal
nearest-player search spans groups; a group restriction is optional.

## Persistence

The model is bounded, versioned JSON with numeric scales, weights, centres and
projection state. `validate_model` checks its schema and internal consistency.
It does not establish trust: a serving loader must also verify an externally
retained expected digest and the dataset/model authorization. No pickle or
joblib object is loaded. Changes to source evidence or approval require artifact
revalidation rather than trusting a cached model forever.

Focused fictional checks:

```powershell
python -B -m unittest discover -s tests -p test_periods.py -v
python -B -m unittest discover -s tests -p test_model.py -v
```
