# zotero-agent

`zotero-agent` lets Pi use one Zotero Desktop library as research material.
Zotero stays where you organize and maintain the library. Pi can look things
up and open a downloaded attachment, but it cannot change the library.

## Design philosophy

- **Let Zotero be Zotero.** Use its existing search and library API rather than
  building another index or inventing a new tool for every kind of lookup.
- **Separate looking up an item from opening its file.** Finding a reference
  shouldn’t give Pi access to the whole Zotero folder. Share one attachment
  through the desktop’s existing file-sharing mechanism when it’s needed.
- **Keep the integration small.** Reuse the desktop and sandbox boundaries
  instead of adding another sync service, file transport, or copy of the library.
