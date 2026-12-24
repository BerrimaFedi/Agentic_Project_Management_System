# Splitting and merging stories
## Splitting patterns
Split along lines the user can notice: by workflow step, by business rule, by type of data, by user role, by operation (create, read, update, delete), or by delivering the simple case first and the exceptions later. Move heavy performance or security work into a later story or an enabler when the first version is useful without it.
## Splits to avoid
Do not split by technical layer, such as one story for the database and one for the interface: neither part has value alone. After a split, each part keeps its own benefit and its own acceptance criteria, and together they still cover the original requirement.
## Merging
Merge stories that are too small to matter separately or that can never ship alone. The merged story keeps every acceptance criterion and every link to the requirements.
