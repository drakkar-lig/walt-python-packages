# Instructions for coding agents (walt-python-packages)


## Developer documentation

- After any code change, check whether the developer docs must be updated
  accordingly: `doc/walt/doc/md/developer.md` and `doc/walt/doc/md/dev-*.md`.
  Look for descriptions of the code you changed (APIs, contracts between
  components, file locations, workflows, Makefile targets, etc.) and fix
  any outdated statement. Include the doc update in the same commit as the
  code change.
- Writing rules for these files (headers, links to other topics, mandatory
  entry in `doc/walt/doc/sphinx/index_rst_tables`) are described in
  `dev-walt-python-packages.md`, section "Writting new documentation files".
  Check the result with `make compile-doc`.
- In markdown files, leave two empty lines between a paragraph (or code
  block) and the next heading, and one empty line between consecutive
  headings.


## User documentation

- Apart from the developer docs above, most files of `doc/walt/doc/md/`
  (shown by `walt help show <topic>`) are user-oriented, not
  developer-oriented. Only add technical details to pages which already
  contain some (e.g. `vpn-boot.md`, `vpn-security.md`), or ask the user
  first.
- In a user-oriented page (e.g. `vpn.md`), describe a feature with one
  sentence about its high-level goal and its setup procedure, and refer to
  the technical page for the details.


## Tests

- When fixing or adding something, check whether a test should be added in
  `test/` (e.g. `test/py-api-nodes.py` for API features on nodes), in the
  same commit. Run it with `dev/test.sh <test-name>` (e.g. `py-api-nodes`).
- Server unit tests are in `server/tests` (run them with `make unit-test`).


## Compatibility

- The walt client and server always run the same version: when connecting,
  the client checks the version of the server and auto-upgrades if needed.
  Thus, do not write compatibility code between different client and server
  versions; protocol changes can assume both sides are updated together.
- Server changes must not break OS images already published: images keep
  booting on newer servers. If an image needs a newer server feature, it must
  declare `LABEL walt.server.minversion="<N>"` in its Dockerfile. See
  `doc/walt/doc/md/dev-walt-init.md` for the rules about the node-side boot
  scripts.


## Build, install and test on the server

These commands act on the walt server of the machine, i.e. on a live platform.

- `make install` builds all packages (including the doc), installs them in a
  new virtual environment `.venvs/<date-time>`, makes the symlink `.venv`
  point to it, and then runs `walt-server-setup`, which reconfigures and
  restarts the walt server (and thus its virtual nodes); the previous
  virtual environment is removed at the end (see `dev/venv-install.sh`).
  It is a full reinstall, not a mandatory build step: only use it when
  needed. Python tools installed by hand in `.venv` are not kept.
- To test a code change quickly, prefer `make quick-venv-update` (copies the
  modified files into `.venv`), followed by `systemctl restart walt-server`
  for server code.
- To check documentation changes only, `make compile-doc` is enough;
  `make quick-doc-update` also copies the result to `.venv` (served at
  `http://<server>/doc`).
- There is no partial install (e.g. of the client or the doc only): the
  walt packages depend on each other with exact versions.
- Never run `make install` or `walt-server-setup` from a git worktree: they
  would install a separate `.venv` and repoint the `/usr/local/bin/walt-*`
  links into the worktree. To test the code of a worktree on the server:
  - build all the packages installed on a server there, since they depend
    on each other with exact versions (`<walt-version>+<git-hash>`):
    `make PACKAGES="common virtual doc client server" build-packages`;
  - install all these wheels in the `.venv` of the main repository
    (`pip install --no-deps --force-reinstall <pkg>/dist/*.whl ...`), then
    restart `walt-server`;
  - this does not apply changes made by `walt-server-setup` (configuration
    files, systemd units, etc.): test those from the main repository;
  - when done, restore the main repository state with `make install` there.
- Run these commands with no other python virtual environment active (e.g.
  `env -u VIRTUAL_ENV make install`): the build scripts only activate the
  `.venv` of the repository when `VIRTUAL_ENV` is unset, otherwise the doc
  build (sphinx) fails.
