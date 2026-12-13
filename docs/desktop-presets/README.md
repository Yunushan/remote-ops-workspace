# Desktop gallery

Choose a view from the preset list on the top toolbar. Switching views keeps your
saved profiles and open sessions. **Native** restores the original workspace
with separate toolbars and the layout editor.

These screenshots show Remote Ops Workspace running on Windows with PyQt6.
The windows use the normal desktop startup path. The first window has an empty
profile store. The other examples use nine fictional profiles in a temporary
store. No connections were made. The icons and branding belong to Remote Ops
Workspace. Platform fonts, scaling and window size affect the layout.

## MobaXterm-style

Use **Start local terminal** to open a shell or **New session** to configure a
connection. The gold star brings back the sessions tree. Right-click the side
rail for the Favorites filter or vertical labels. The light and dark choices
apply to the current window and leave terminal colors unchanged.

![First launch with the dark ribbon, quick connect, vertical rail and theme choices](mobaxterm.png)

With saved profiles, the home page adds search, recent sessions and recovery.
The ribbon switches to icons in narrow windows.

![Grouped user sessions alongside the home page and its search field](saved-sessions.png)

The session editor groups popular protocols above the connection fields.
**All protocols** includes the rest. The icon row wraps when you narrow the dialog.

![New session dialog showing the SSH fields, protocol choices and settings tabs](new-session.png)

## mRemoteNG-style

Select a connection to inspect its properties in the **Config** pane.
Use the search box below the tree to narrow the list. The gray area holds
open connection tabs. Notifications appear at the bottom.

![Connections and Config stacked on the left of the empty document area](mremoteng.png)

Choose **Edit** in the Config pane to change a saved connection. The editor
groups fields under Display, Connection, Protocol and Advanced.

![Connection properties grouped under blue section headings](mremoteng-editor.png)

## SecureCRT-style

Press **Alt+K** to filter the Session Manager and **Enter** to select the first
match. **Ctrl+K** opens the finder on the Start Page. The host and keyword
fields stay in the toolbar.

![Dark Session Manager with a compact toolbar and a filtered-session field](securecrt.png)

Open **Session Options** and select a category to change its settings. On a
narrow screen the category tree becomes a drop-down. If a field needs a
correction, the editor opens its category for you.

![Session Options with Connection selected and authentication and port forwarding beneath it](securecrt-editor.png)

## Remmina-style

Choose a protocol and type a name or server to filter the connection list.
**Enter** moves focus to the list. Use the plus button to add a profile.

![Full-width list with Name, Group, Server, Plugin and Port columns](remmina.png)

The profile editor keeps the name, protocol and group visible while you
move between the connection, tunnel and notes tabs.

![The Basic tab in the light remote desktop profile editor](remmina-editor.png)

## Termius-style

Open a group to narrow the host cards. Select a host once to inspect or edit it.
Double-click or press **Enter** on a host to open it. **Vaults** returns to
the catalog from an open session.

![Dark Vault with group and host cards and a searchable inventory](termius.png)

**New Host** opens the editor on the right side of the vault. **Label**
becomes the saved profile name. Use **Address** for the server.

![Navy host editor showing General, Connection and Credentials sections](termius-editor.png)

## Verification

Run `python -m pytest -q tests/test_gui_desktop_catalog.py` with the desktop
and development dependencies installed to check the normal startup layouts,
filtering, keyboard navigation, editor resizing and preset transitions.
The [GUI design guide](../GUI_DESIGN.md) describes the separate synthetic
reference views used by the automated render checks.
