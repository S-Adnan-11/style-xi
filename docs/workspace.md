# Saved scouting work

`style_xi.workspace` keeps named shortlists and plain-text notes in session-owned
values. Each operation returns a detached workspace. Assign the returned value
after it succeeds; a failed operation leaves the current session unchanged.

```python
from style_xi.workspace import new_workspace, make_entry, add_entry, export_workspace

workspace = new_workspace("Summer options")
entry = make_entry(period, dataset_id="example", model_id="fixed-model", note="Watch the next match.")
workspace = add_entry(workspace, "Summer options", entry)
download = export_workspace(workspace)
```

An entry binds the full provider, player, competition, season, stage, club, period
and spell. A player at another club or during another period gets a separate
entry. Saving the same period twice in one list preserves its existing note.
Saved dataset and model labels describe the original save; they grant no access
and do not restore an old distance.

`create_list`, `rename_list` and `update_note` return new values. `remove_entry`
and `clear_list` return `(workspace, undo_token)`; `restore` accepts that token
only while the workspace still matches the operation's result. Undo cannot
overwrite newer edits silently.

For imports, call `preview_import(bytes, available_period_ids)` first. It returns
the proposed workspace, list/entry counts and unavailable period IDs. On the
user's import action, assign `import_workspace(current, bytes)`. Unknown periods
retain their original identity and note. They never attach to a similarly named
player. Imported files cannot specify trusted datasets, model state or approval.

Limits are 1 MiB UTF-8 JSON, 50 named lists, 250 entries across all lists,
80 characters per list name and 2,000 characters per note. The parser rejects
duplicate keys, unsupported versions/fields, excessive nesting, invalid period
identities, non-finite numbers and unsafe Unicode controls. Notes support line
breaks and tabs. List names ignore case and Unicode composition for duplicates.

`export_report` produces escaped Markdown containing saved identities, notes,
dataset/model context and coverage limits. Current exposure is included only
when the caller supplies the exact current period. The export recalculates no
distances and embeds no remote image, raw cache, credentials or filesystem path.
The app must render notes as text and keep mutable workspaces outside shared
caches.
