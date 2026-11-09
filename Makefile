
# ** installing the code on the local machine:
# $ make 					# or make install
# $ make client.install		# install the client only (and common, its dependency)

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
# ttypage and trackexec are not walt-* packages: they have their own
# version number (see dev/metadata.py), so they are not uploaded by
# `make upload`.
INDEPENDENT_PACKAGES=ttypage trackexec
# common must be installed 1st (needed by others), then virtual
INSTALLABLE_PACKAGES_ON_SERVER=common ttypage trackexec virtual doc client server
INSTALLABLE_PACKAGES_ON_CLIENT=common ttypage doc client
INSTALLABLE_PACKAGES_ON_CLIENT_G5K=common ttypage client doc client-g5k
GNUMAKEFLAGS=--no-print-directory

upper=$(shell echo '$1' | tr '[:lower:]-' '[:upper:]_')
ROOT_DIR:=$(shell dirname $(realpath $(firstword $(MAKEFILE_LIST))))
PYTHON:=$(ROOT_DIR)/dev/python.sh
PIP=$(PYTHON) -m pip
BUILD=$(PYTHON) -m build

# ------

install: server.install

%.install:
	@$(MAKE) PACKAGES="$(INSTALLABLE_PACKAGES_ON_$(call upper,$*))" install-packages
	@[ "$*" = "server" ] && $(ROOT_DIR)/.venv/bin/walt-server-setup || true

doc.install:
	@$(MAKE) PACKAGES="ttypage doc" install-packages

$(INDEPENDENT_PACKAGES:%=%.install): %.install:
	@$(MAKE) PACKAGES="$*" install-packages

uninstall:
	@$(MAKE) PACKAGES="$(ALL_PACKAGES) $(INDEPENDENT_PACKAGES)" uninstall-packages

# parallel make -j steps could fail if trying to uninstall several
# namespace packages in parallel: so uninstall steps should be sequential.
# however, build steps can be run in parallel.
install-packages:
	@$(MAKE) PACKAGES="$(PACKAGES)" uninstall-packages build-packages
	@$(PIP) install -q $(patsubst %,./%/dist/*.whl,$(PACKAGES))

uninstall-packages:
	@for p in $(PACKAGES); do $(MAKE) $$p.uninstall; done

build-packages: build.pip-package black.pip-package
	@dev/build-packages.sh $(PACKAGES)

pull: $(patsubst %,%.pull,$(INSTALLABLE_PACKAGES_ON_SERVER))

clean: $(patsubst %,%.clean,$(ALL_PACKAGES))

%.clean:
	cd $*; pwd; rm -rf dist build *.egg-info

%.pip-package:
	@$(PIP) show "$*" >/dev/null 2>&1 || $(PIP) install -q "$*"

compile-doc:
	@dev/compile-doc.sh $(ROOT_DIR)

%.build:
	@$(MAKE) PACKAGES="$*" build-packages

$(INDEPENDENT_PACKAGES:%=%/setup.py): %/setup.py: dev/metadata.py dev/setup-updater.py
	@echo updating $*/setup.py
	@dev/setup-updater.py $*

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

$(INDEPENDENT_PACKAGES:%=%.uninstall): %.uninstall:
	@$(PIP) show $* >/dev/null 2>&1 && $(PIP) uninstall -q -y $* || true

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
