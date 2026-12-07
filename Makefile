
# ** installing the code on the local machine (a walt server):
# $ make 					# or make install
# $ make quick-venv-update	# copy the files modified in git to .venv
# $ make quick-doc-update		# compile the doc and copy it to .venv

# ** uploading the code to pypi (python package index) or pypitest
# $ make upload				# upload all packages
#
# Notes:
# - upload is directed to the appropriate repo depending on which git branch you are in:
#     - master  -> pypi
#     - test    -> pypitest
#     - [other] -> [forbidden]
# - targeting a specific component is not allowed in this case,
#   because the upload number is used for the version of each component,
#   so we must upload them all at once.

ALL_PACKAGES=common doc virtual server node client client-g5k
# the packages installed by "make install"; they depend on each other with
# exact versions (including the git hash), so they are always installed
# together (no partial install).
INSTALLABLE_PACKAGES=common virtual doc client server
GNUMAKEFLAGS=--no-print-directory

ROOT_DIR:=$(shell dirname $(realpath $(firstword $(MAKEFILE_LIST))))
PYTHON:=$(ROOT_DIR)/dev/python.sh
PIP=$(PYTHON) -m pip
BUILD=$(PYTHON) -m build

# ------

# build the packages, install them in a new virtual environment and replace
# the symlink .venv; the previous virtual environment is removed at the end,
# once walt-server-setup has restarted the services which were using it
# (see dev/venv-install.sh).
install:
	@$(MAKE) PACKAGES="$(INSTALLABLE_PACKAGES)" build-packages
	@dev/venv-install.sh install $(patsubst %,./%/dist/*.whl,$(INSTALLABLE_PACKAGES))
	@$(ROOT_DIR)/.venv/bin/walt-server-setup
	@dev/venv-install.sh cleanup

uninstall:
	@$(MAKE) PACKAGES="$(ALL_PACKAGES)" uninstall-packages

# parallel make -j steps could fail if trying to uninstall several
# namespace packages in parallel: so uninstall steps should be sequential.
# however, build steps can be run in parallel.
uninstall-packages:
	@for p in $(PACKAGES); do $(MAKE) $$p.uninstall; done

build-packages: build.pip-package black.pip-package
	@dev/build-packages.sh $(PACKAGES)

pull: $(patsubst %,%.pull,$(INSTALLABLE_PACKAGES))

clean: $(patsubst %,%.clean,$(ALL_PACKAGES))

%.clean:
	cd $*; pwd; rm -rf dist build *.egg-info

%.pip-package:
	@$(PIP) show "$*" >/dev/null 2>&1 || $(PIP) install -q "$*"

compile-doc:
	@dev/compile-doc.sh $(ROOT_DIR)

# like quick-venv-update, this does not change the version of the installed
# packages: it just copies the compiled doc (and its markdown sources)
# to .venv, where "walt help show" and the web server of walt read them.
quick-doc-update: compile-doc
	@doc_dir="$$($(PYTHON) -c 'import os, walt.doc; print(os.path.dirname(walt.doc.__file__))')" && \
		for d in html md; do \
			rm -rf "$$doc_dir/$$d.new" && \
			cp -r "doc/walt/doc/$$d" "$$doc_dir/$$d.new" && \
			rm -rf "$$doc_dir/$$d" && mv "$$doc_dir/$$d.new" "$$doc_dir/$$d" && \
			echo "updated $$doc_dir/$$d"; \
		done

%.build:
	@$(MAKE) PACKAGES="$*" build-packages

%/setup.py: common/walt/common/version.py dev/metadata.py dev/setup-updater.py
	@echo updating $*/setup.py
	@dev/setup-updater.py "walt-$*"

update-setup: black.pip-package
	@echo updating all setup.py files
	@dev/setup-updater.py

quick-venv-update:
	@dev/quick-venv-update.sh

clean:
	find . -name \*.pyc -delete

%.uninstall:
	@$(PIP) show walt-$* >/dev/null 2>&1 && $(PIP) uninstall -q -y walt-$* || true

upload: keyrings.cryptfile.pip-package wheel.pip-package auditwheel.pip-package
	./dev/upload.sh $(ALL_PACKAGES)

freeze-deps: black.pip-package
	./dev/requirements-updater.py freeze
	dev/setup-updater.py "walt-server"

unfreeze-deps: black.pip-package
	./dev/requirements-updater.py unfreeze
	dev/setup-updater.py "walt-server"

test:
	@./dev/test.sh

test-debug:
	@./dev/test.sh --debug

# unit tests (they do not need a running WalT platform)
unit-test: pytest.pip-package
	@$(PYTHON) -m pytest -q -p no:cacheprovider server/tests

.PHONY: test test-debug unit-test
