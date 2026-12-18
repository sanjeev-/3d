# Agent instructions

## Shots and sets

Shot `.blend` files and asset `.blend` files are the source of truth. Edit them directly in Blender (or with a
throwaway script outside the project); don't add per-shot Python build scripts. Back up a `.blend` before
changing it, and remember the user may have it open in Blender: a save from an open session overwrites changes
made on disk, so tell them to reopen (File → Revert) after you edit a file.

### Linking a set into a shot

A set file (e.g. `projects/<project>/assets/sets/lounge.blend`) is organised into top-level collections.

- **Link every top-level collection of the set's scene except the one named `Scene`.** Link them as
  collections (Link, not Append), nested under one local collection in the shot named `SET • <set name>`.
  Nested child collections come along with their parent.
- **Never link the `Scene` collection or anything in it.** `Scene` is the set's own working area: its preview
  camera, test lights and anything else that should stay in the set file. Whatever the user wants every shot to
  get (lights, practicals, effects such as dust motes) goes in another top-level collection.
- **Link collections, never individual objects.** Anything the user later adds to a linked collection then
  appears in every shot that uses the set, with no per-shot update.
- **Link the set's World** and make it the shot's world.
- Keep library paths relative (`//../../assets/sets/<set>.blend`).
- Shot-specific work stays local to the shot: the camera, character placement, pose and animation, and lighting
  for that camera set-up (e.g. a key light). If a linked set object needs a per-shot change, make a library
  override in the shot instead of editing the set.
