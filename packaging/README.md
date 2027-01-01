# Building packages with GitHub Actions

The **Build Windows and Linux packages** workflow runs only on demand.
Open **Actions**, select the workflow, and choose **Run workflow**.
Enter a version such as `2027.1.0` without the leading `v`.
The input description shows a release link and the latest version known when
the workflow was edited. GitHub's dispatch form cannot populate this value
dynamically. The run summary displays the current latest release.

To see the latest release **before** entering a version, run
`./packaging/request-release.ps1` from a local checkout. This helper requires
GitHub CLI (`gh`) and launches the workflow on `main` after prompting.

After both builds succeed, the workflow creates the tag `v2027.1.0` and
publishes a GitHub Release with the Windows installer, Linux package and
an explicit `METEOR-X-2027.1.0-Source.zip` asset.
The tag points to a commit containing the requested version and UTC build
number. The selected branch is left unchanged. Existing tags are rejected.
The files are also available under **Artifacts** in the workflow run.
The Windows and Debian artifacts are uploaded without an additional ZIP.
The Linux package targets amd64 and is built on Ubuntu 22.04.
It is intended for compatible Debian/Ubuntu releases with glibc 2.35 or later.
Install it with `sudo apt install ./meteor-x_*.deb` from the download folder.
The application is available from the desktop menu or with `meteor-x`.

The Windows installer includes the Airspy and HackRF libraries present in the
repository. The public source archive does not contain `rtlsdr.dll` or
`zadig.exe`; these are included only if supplied in their respective
`drivers/` folders. RTL-SDR users may need to provide a compatible installed
library. Other receiver libraries may also require their vendor's runtime.
The workflow does not sign installers. If publishing fails after the tag
has been pushed, use the existing tag to finish the release on GitHub.
