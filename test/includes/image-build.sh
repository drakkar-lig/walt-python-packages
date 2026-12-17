
IMAGE_BUILD_GIT_URL=https://github.com/eduble/pc-x86-64-test-suite-mod

test_walt_image_build() {
    image_name_dir="$1"
    image_name_url="$2"

    walt node create $(test_suite_node)
    tmpdir=$(mktemp -d)

    # build from dir
    cd $tmpdir
    git clone $IMAGE_BUILD_GIT_URL .
    # make the build context unique, otherwise the layer cache of a
    # previous run would skip the build steps, 'RUN --on-node' included
    date +%s%N > testfile
    walt image build --from-dir . \
        --file Dockerfile --target final \
        --with-node $(test_suite_node) $image_name_dir
    cd

    # build from url
    walt image build --from-url $IMAGE_BUILD_GIT_URL --sub-dir / \
        --with-node $(test_suite_node) $image_name_url

    # retrieve the file /root/test-result of each image
    # and verify they both contain OK
    walt image cp $image_name_dir:/root/test-result $tmpdir/test-result-dir
    res_dir="$(cat $tmpdir/test-result-dir)"
    walt image cp $image_name_url:/root/test-result $tmpdir/test-result-url
    res_url="$(cat $tmpdir/test-result-url)"
    if [ "$res_dir" != "OK" ]
    then
        echo "Failed: walt image build --from-dir" >&2
        exit 1
    fi
    if [ "$res_url" != "OK" ]
    then
        echo "Failed: walt image build --from-url" >&2
        exit 1
    fi

    # kill the client during a 'RUN --on-node' command, and verify that
    # the server reboots the node on its own image
    mkdir $tmpdir/killed-build
    {
        echo "FROM waltplatform/pc-x86-64-default"
        echo "RUN --on-node echo running-$(date +%s%N); sleep 300"
    } > $tmpdir/killed-build/Dockerfile
    walt image build --from-dir $tmpdir/killed-build \
        --with-node $(test_suite_node) ${image_name_dir}-killed \
        > $tmpdir/killed-build.log 2>&1 < /dev/null &
    client_pid=$!
    timeout 180 sh -c \
        "until grep '^running-' $tmpdir/killed-build.log; do sleep 1; done"
    kill -TERM $client_pid
    sleep 5  # let the server detect it and reboot the node
    timeout 180 walt node wait $(test_suite_node)
    if walt node run $(test_suite_node) ls /.run-on-node.sh
    then
        echo "Failed: node still on the image of the killed build" >&2
        exit 1
    fi

    # cleanup
    walt node remove $(test_suite_node)
    rm -rf $tmpdir
}

