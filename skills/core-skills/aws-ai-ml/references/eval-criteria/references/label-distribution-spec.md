# Label Distribution Spec

The spec `data-inspection.md` Step 3 runs as one Data Quality job. Every criterion is `code!` and
`scope: aggregate`: the job computes them over every row of the dataset with no per-row model calls,
and returns the row count, the label distribution, and a sample of 20 rows in its report. The agent
never opens the dataset.

## Placeholders

Fill these from Step 2's head rows and the use-case spec. Change nothing else in the template.

| Placeholder  | What to write                                                                                                                                             | Example                                                                                                             |
| ------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `{TARGET}`   | The field holding the gold answer. A dotted name is a path into nested objects.                                                                           | `label`, `provision_type`, `relations`, `output.answer`                                                             |
| `{ITEM_KEY}` | When the target is a list of objects, the key that holds each object's category. Otherwise `-`.                                                           | `relation_type` for `relations: [{"chemical_mention_id": …, "relation_type": "INHIBITOR"}]`; `-` for `label: "Yes"` |
| `{GROUP}`    | With-group template only: the field that splits the rows into sub-populations (a task, a source, a domain). Use the no-group template when there is none. | `task_name`                                                                                                         |

Criterion ids are read by `scripts/dq_to_data_profile.py`. Do not rename them.

## Template — with a group field

```markdown
# Label distribution — no per-row model calls

## Criteria

- id: row_count
  type: code!
  scope: aggregate
  description: Count all rows. Also count the rows that have no labels, where the labels of a row are taken from the value at `{TARGET}` (a dotted name is a path into nested objects) as follows: a string, number or boolean is one label; a list contributes each element that is a string, number or boolean, and for each element that is an object, that object's value at key `{ITEM_KEY}` when it is a string, number or boolean; a missing value, null, or an empty list gives no labels. Return the value as a dictionary {"rows": total row count, "rows_missing_target": number of rows with no labels}. Set the verdict to true. If there are no rows, return value null and verdict null with reason 'empty input'.
- id: label_distribution
  type: code!
  scope: aggregate
  description: The labels of a row are taken from the value at `{TARGET}` (a dotted name is a path into nested objects): a string, number or boolean is one label; a list contributes each element that is a string, number or boolean, and for each element that is an object, that object's value at key `{ITEM_KEY}` when it is a string, number or boolean; a missing value, null, or an empty list gives no labels. Within a row, count each distinct label once. Key each label by json.dumps of the label, so that true, 1 and "1" stay distinct. For every label, count the rows in which it occurs. If there are at most 500 distinct labels, report all of them; otherwise report the 100 labels with the highest row counts, breaking ties by key in ascending order. Return the value as a dictionary {"distinct": number of distinct labels, "values": {label_key: row count}, "other_labels": number of distinct labels not reported}. Set the verdict to true. If no row has a label, return value null and verdict null with reason 'no labels'.
- id: label_set_sizes
  type: code!
  scope: aggregate
  description: The labels of a row are taken from the value at `{TARGET}` (a dotted name is a path into nested objects): a string, number or boolean is one label; a list contributes each element that is a string, number or boolean, and for each element that is an object, that object's value at key `{ITEM_KEY}` when it is a string, number or boolean; a missing value, null, or an empty list gives no labels. For each row, count its distinct labels, keying each label by json.dumps of the label. Return the value as a dictionary {number of distinct labels as a string: number of rows with that many}, including "0" for rows with no labels. Set the verdict to true. If there are no rows, return value null and verdict null with reason 'empty input'.
- id: label_distribution_by_group
  type: code!
  scope: aggregate
  description: Group the rows by json.dumps of the value at `{GROUP}` (a dotted name is a path into nested objects; a missing value counts as null). The labels of a row are taken from the value at `{TARGET}` (a dotted name is a path into nested objects): a string, number or boolean is one label; a list contributes each element that is a string, number or boolean, and for each element that is an object, that object's value at key `{ITEM_KEY}` when it is a string, number or boolean; a missing value, null, or an empty list gives no labels. Within a row, count each distinct label once. Key each label by json.dumps of the label. For each group, count its rows and, for every label, the rows of that group in which it occurs. Within a group, if there are at most 500 distinct labels, report all of them; otherwise report the 100 labels with the highest row counts, breaking ties by key in ascending order. Return the value as a dictionary {group_key: {"rows": row count of the group, "distinct": number of distinct labels in the group, "values": {label_key: row count}, "other_labels": number of distinct labels of the group not reported}}. Set the verdict to true. If there are no rows, return value null and verdict null with reason 'empty input'.
- id: representative_sample
  type: code!
  scope: aggregate
  description: Select 20 rows (all rows if the dataset has fewer than 20). Order all rows by the hex digest of hashlib.sha256 over the UTF-8 bytes of the string "42:" followed by the row's `id` (or the row's JSON serialization with sort_keys=True if the row has no `id` field), ascending. Group the rows by json.dumps of the value at `{GROUP}` (a dotted name is a path into nested objects; a missing value counts as null), keeping that order within each group, and sort the groups by their key in ascending order. Take rows in rounds: in each round, go through the groups in order and take the next unchosen row of each group that still has one; stop as soon as 20 rows are chosen or no rows remain. Do NOT import random. Return the value as a dictionary {"seed": 42, "allocation": {group_key: number of rows chosen from that group}, "rows": the chosen records copied in full, in the order they were chosen}. Set the reason to state the number of rows chosen. Set the verdict to true. If there are no rows, return value null and verdict null with reason 'empty input'.
```

## Template — no group field

The same criteria without `label_distribution_by_group`; the sample treats every row as one group
named `all`.

```markdown
# Label distribution — no per-row model calls

## Criteria

- id: row_count
  type: code!
  scope: aggregate
  description: Count all rows. Also count the rows that have no labels, where the labels of a row are taken from the value at `{TARGET}` (a dotted name is a path into nested objects) as follows: a string, number or boolean is one label; a list contributes each element that is a string, number or boolean, and for each element that is an object, that object's value at key `{ITEM_KEY}` when it is a string, number or boolean; a missing value, null, or an empty list gives no labels. Return the value as a dictionary {"rows": total row count, "rows_missing_target": number of rows with no labels}. Set the verdict to true. If there are no rows, return value null and verdict null with reason 'empty input'.
- id: label_distribution
  type: code!
  scope: aggregate
  description: The labels of a row are taken from the value at `{TARGET}` (a dotted name is a path into nested objects): a string, number or boolean is one label; a list contributes each element that is a string, number or boolean, and for each element that is an object, that object's value at key `{ITEM_KEY}` when it is a string, number or boolean; a missing value, null, or an empty list gives no labels. Within a row, count each distinct label once. Key each label by json.dumps of the label, so that true, 1 and "1" stay distinct. For every label, count the rows in which it occurs. If there are at most 500 distinct labels, report all of them; otherwise report the 100 labels with the highest row counts, breaking ties by key in ascending order. Return the value as a dictionary {"distinct": number of distinct labels, "values": {label_key: row count}, "other_labels": number of distinct labels not reported}. Set the verdict to true. If no row has a label, return value null and verdict null with reason 'no labels'.
- id: label_set_sizes
  type: code!
  scope: aggregate
  description: The labels of a row are taken from the value at `{TARGET}` (a dotted name is a path into nested objects): a string, number or boolean is one label; a list contributes each element that is a string, number or boolean, and for each element that is an object, that object's value at key `{ITEM_KEY}` when it is a string, number or boolean; a missing value, null, or an empty list gives no labels. For each row, count its distinct labels, keying each label by json.dumps of the label. Return the value as a dictionary {number of distinct labels as a string: number of rows with that many}, including "0" for rows with no labels. Set the verdict to true. If there are no rows, return value null and verdict null with reason 'empty input'.
- id: representative_sample
  type: code!
  scope: aggregate
  description: Select 20 rows (all rows if the dataset has fewer than 20). Order all rows by the hex digest of hashlib.sha256 over the UTF-8 bytes of the string "42:" followed by the row's `id` (or the row's JSON serialization with sort_keys=True if the row has no `id` field), ascending, and take the first 20 rows of that order. Do NOT import random. Return the value as a dictionary {"seed": 42, "allocation": {"all": number of rows chosen}, "rows": the chosen records copied in full, in that order}. Set the reason to state the number of rows chosen. Set the verdict to true. If there are no rows, return value null and verdict null with reason 'empty input'.
```
