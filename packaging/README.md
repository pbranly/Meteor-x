# Building packages with GitHub Actions

The **Build Windows and Linux packages** workflow runs only on demand.
Open **Actions**, select the workflow, and choose **Run workflow**.
Enter a version such as `2027.1.0` without the leading `v`.
The input description shows the version known when the workflow file was
updated. GitHub's dispatch form cannot populate the release name dynamically.
The release workflow can update this description after publication. Configure
the repository Actions secret `WORKFLOW_UPDATE_TOKEN` with a GitHub credential
authorized to update workflow files on `main`. Without it, the sync reports
a warning and the form description must be updated manually. The separate
**Update release number in workflow form** workflow also runs on published
releases and can be started manually.
The run summary displays the
current latest release name, version without the leading `v`, and link.
The `prepare` job also exposes the number as its `latest_version` output.

To see the latest release **before** entering a version, run
`./packaging/request-release.ps1` from a local checkout. This helper requires
GitHub CLI (`gh`) and launches the workflow on `main` after prompting.

After all four builds succeed, the workflow creates the tag `v2027.1.0` and
publishes a GitHub Release with these assets

- `meteor-x_2027.1.0_win64.exe`
- `meteor-x_2027.1.0_win-arm64.exe`
- `meteor-x_2027.1.0_amd64.deb`
- `meteor-x_2027.1.0_arm64.deb`
- `METEOR-X-2027.1.0-Source.zip`
The tag points to a commit containing the requested version and UTC build
number. The selected branch is left unchanged. Existing tags are rejected.
The files are also available under **Artifacts** in the workflow run.
The Windows and Debian artifacts are uploaded without an additional ZIP.
The amd64 Linux package is built on Ubuntu 22.04 and requires glibc 2.35 or
later. The arm64 package is built on Ubuntu 24.04 and requires glibc 2.39
or later. Other library dependencies must also be available on the target system.
Install it with `sudo apt install ./meteor-x_*.deb` from the download folder.
The application is available from the desktop menu or with `meteor-x`.

The Windows installer includes the Airspy and HackRF libraries present in the
repository. The public source archive does not contain `rtlsdr.dll` or
`zadig.exe`; these are included only if supplied in their respective
`drivers/` folders. RTL-SDR users may need to provide a compatible installed
library. Other receiver libraries may also require their vendor's runtime.
The Windows ARM64 installer does not include the repository's x64 receiver
libraries. Install compatible ARM64 receiver libraries and drivers separately.
The workflow does not sign installers. If publishing fails after the tag
has been pushed, use the existing tag to finish the release on GitHub.
