# Seed: marks

A command-line bookmark manager.

- Save a URL with a title and any number of tags.
- Reject anything that isn't an http or https URL.
- Treat two URLs as the same bookmark if they differ only in the case of the host or a trailing slash.
  Saving a duplicate updates the existing bookmark instead of adding a second one.
- List bookmarks, newest first, optionally filtered by a tag.
- Search titles and URLs for a word, case-insensitively.
- Delete a bookmark by its id.
- Export everything as a Markdown list grouped by tag.
