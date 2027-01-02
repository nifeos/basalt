# basalt

[![gate](https://github.com/nifeos/basalt/actions/workflows/gate.yml/badge.svg?branch=main)](https://github.com/nifeos/basalt/actions/workflows/gate.yml?query=branch%3Amain)
[![license](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue.svg)](https://github.com/nifeos/basalt#licenses)

The first-party distribution of [nife](https://github.com/nifeos/nife).

The naming convention, so nobody has to ask: the kernel is named for the core (`nife`, Suess's
nickel-iron), distributions are named for rocks, and a mineral is simply the fitting name for a
program of this OS. Programs do not need to be named minerals; that is the convention, not a
requirement (calef, 2026-10-28 UTC). A rock is an aggregate of minerals the way a distribution
is an aggregate of programs. There are hundreds of named rocks, so naming your own distribution
requires no permission and no coordination with this project; only `basalt` is reserved.

What a distribution actually packages is an open question, recorded in the design record
([`design/what-a-distribution-packages.md`](https://github.com/nifeos/record/blob/main/design/what-a-distribution-packages.md)).

## What is here today

The smallest thing that is still a distribution: one component, pinned, and a gate that proves the
pin builds and passes its own system test. Nothing has moved out of the nife repository, and nife
does not know basalt exists.

- [`pins.toml`](pins.toml) names each component by repository and full commit id. Today that is
  `nife`, which the gate builds, and `record`, the design record (`nifeos/record`), which has no
  build: its pin says which commit of the record goes with this distribution.
- [`gate`](.github/workflows/gate.yml) checks out the pinned commit and runs nife's own
  `script/ci-build test` there: the toolchain and QEMU that commit names, then each architecture's
  kernel and programs built and the system test suite booted under QEMU on aarch64, riscv64 and
  x86_64. It also checks out the record at the `[record]` pin the pull request proposes and points
  nife's record reader at it, so the system test checks the record the pull request proposes. The
  test kernels and program archives are kept as the run's artifact for 14 days. Its
  `lint` job runs `helpers/packages.py check`, ruff on `helpers/*.py`, the helpers' tests
  (`helpers/tests/`) and typos on the tree.
- [`codeql`](.github/workflows/codeql.yml) scans the workflows and the Python helpers. Dependabot
  keeps the actions current; every action is pinned by commit SHA.
- [`pin bump`](.github/workflows/pin-bump.yml) runs daily at 06:17 UTC and on the record's
  `record-merged` dispatch (a manual dispatch proposes a chosen nife commit). If nife's `main` has
  moved, it moves both pins on the branch `pin/nife` and opens (or updates) one pull request, and
  the gate runs on it: `[nife]` to nife's `main` head and `[record]` to the record's `main` head, in
  the same pull request, because the record's generated mutation pages are generated from nife at
  the nife pin and the pair must move together. It also records the new `[package_digest]` lines.
  When a nife pin lands on `main` (the workflow also runs on a push to `main` that touches
  `pins.toml`, with the daily schedule as a fallback), it runs `nifeos/record`'s `script/lint` at
  that pin and opens or updates one open issue in `nifeos/record` for the failing sections, with the
  pin commit and the record commit. The issue carries the five fields triage asks for (Customer,
  Driver, Scope, Acceptance and Dependencies). The issue carries the label `main-red`, and its
  native `Priority` field is set to `urgent` in the same step; the
  [workflow's header](.github/workflows/pin-bump.yml) says what the label does. An update replaces
  only the workflow's own block and keeps additions others made to the issue. A red record never
  blocks the pin, and closing the issue belongs to the record owner.
- [`record pin bump`](.github/workflows/record-pin-bump.yml) proposes `[record]` on the branch
  `pin/record`, after each merge to the record's main (a dispatch the record sends) and once a day.
  It defers while a nife pin bump is open or due, since that bump carries the record pin, and it
  closes a superseded or already-landed `pin/record` pull request. It does not arm auto-merge.
- [`recipe bump`](.github/workflows/recipe-bump.yml) runs daily at 07:23 UTC and does for each
  watched recipe what the pin bump does for nife (record §328). It proposes the newest upstream
  release past a hold of 7 days (crates.io; the value is provisional) on the branch
  `recipe/<name>`, with the source's SHA-256 from crates.io's index, a patched crate moved with the
  new `Cargo.lock` and the patch file left as it is. It arms auto-merge only when the patch still
  applies, the upstream's license and license files match the recipe, each new package's manifest
  note grants no more than that of the published package main's recipe names
  (tools/manifest_note_compare, built from nife's crates at the pin and moho_abi at the revision
  nife names), the release is still
  listed and not yanked, and the diff is only those version and digest lines; a failed check
  leaves the pull request open with the label `needs-maintainer`. The run on main only plans; it
  pushes an empty commit to `recipe-build/<name>`, and
  [`recipe build`](.github/workflows/recipe-build.yml) builds the release there, off main, with no
  credential, then checks what the build uploaded with main's own helpers and only then pushes and
  arms. Today it watches `ripgrep`;
  `helpers/recipe_bump.py watched` says why each other recipe is not watched.
- [`helpers/pins.py`](helpers/pins.py) is the one reader and writer of `pins.toml`.
- [`recipes/`](recipes/) holds one recipe per package basalt builds. Each names its upstream
  `license` as an SPDX expression and its `license_files`, and the build refuses a recipe missing
  either (`helpers/packages.py check`). Today there are six.
  [`ripgrep`](recipes/ripgrep.toml) names the crate and its one patched dependency, each pinned by
  SHA-256, and the program it installs as (`rg`). [`ioping`](recipes/ioping.toml) and
  [`hackbench`](recipes/hackbench.toml) each name one C file pinned by SHA-256 and the flags it is
  compiled with against the pinned nife's C library. [`sqlite`](recipes/sqlite.toml) names
  SQLite's amalgamation zip, unpacked after its digest is checked, and `speedtest1.c` beside it.
  [`demos`](recipes/demos.toml) is the first first-party package: a `[[bin]]` of the pinned nife's
  own workspace, built at that commit, with nothing fetched, carrying `least_authority_demo`. [`base`](recipes/base.toml) is the base image's
  set, which is every package the image carries; it names no program, because the membership is
  nife's own `packages/<name>.package.toml` files and the image's list is nife's
  `packages/base-image.toml`. `helpers/packages.py base <nife> <repository>` builds it with the
  pinned checkout's own `cargo xtask base-packages`, and `cargo xtask base-image` composes the
  kernel and initial ramdisk from those packages.
- [`patches/`](patches/) holds the patches a recipe applies to its sources, each named in the
  recipe with its SHA-256. Today that is `ripgrep-ignore-walk.patch`, for `ignore`'s parallel
  walker on nife.
- [`helpers/packages.py`](helpers/packages.py) builds every recipe against a nife checkout, with
  that checkout's toolchain, standard library, manifest note and `cargo xtask package`. A C recipe
  also takes that checkout's compiler, C library flags and link script
  (`helpers/c-library-cc.sh`, `helpers/c-library-cflags.sh`, `helpers/build-c-program.sh`). It writes
  a repository in the layout nife's `jig` reads: `rolling/metadata/stand-in-index` and
  `rolling/targets/<stem>.nifepkg`. Beside them it writes each package's source archive,
  `rolling/sources/<name>-<version>-source.tar.gz` (provisional): the exact upstream files the
  recipe fetched, the patches it applied, the recipe, the build script, `pins.toml` and a note
  naming the nife commit it was built and linked with.
- [`packages`](.github/workflows/packages.yml) runs that build at the pin, keeps the repository as
  the run's artifact, and boots the pinned nife's interactive check with the repository named in
  `NIFE_BASALT_REPOSITORY`, so `jig update`, `jig install ripgrep` and `rg --version` are typed at
  the prompt on aarch64, riscv64 and x86_64 (nife milestone 810). The same job runs the pinned
  nife's `rg-threads` rows on that repository: `rg` walking in parallel at four cores, and the
  unmodified `ioping`, `hackbench` and `sqlite` programs. The pair under test is the pin's pair:
  the bytes `publish` serves, on the nife commit they were built against (nife milestone 994).
- That workflow's `composed` job (provisional name) is nife milestone 909's other half, item 4: it
  builds the base packages at the pin with `helpers/packages.py base <nife> <repository> --test`,
  so basalt's own packages are what enter the image, and then composes each architecture's kernel
  and initial ramdisk from them with the pin's `cargo xtask base-image <arch> --from
  repository/test/targets --catalog repository/test/metadata/stand-in-index --test --boot`, and
  types the pin's shell check (`script/swish-check --arch <arch> --composed`) at the composed
  image's prompt. No binary in the ramdisk comes from nife's tree build, and neither do the check's
  disk seed and test recipes. The kernel, and on x86_64 the UEFI boot file, come from the pin's
  `kernel` package. `--test` is what carries the packages no release image holds: `fixtures`,
  which the kernel's boot self-test runs, `demos`, which the shell's check types at, and one per
  test recipe. They land in the `test` channel beside `rolling`, which `publish` never serves.
  Its two composed checks are required; the check names are provisional.
- [`publish`](.github/workflows/publish.yml), a workflow of its own, runs once a `packages` run on
  `main` has passed every job: the packages go on a GitHub Release and the index on GitHub Pages
  at `basalt.nifeos.org`, as the next section says. It is a separate run because `build` runs a
  release's code, which could reach that run's artifacts; it publishes only packages that hash to
  the digests main's recipes record. Every package is
  published with its source archive beside it, on the Release and on Pages. ioping and hackbench
  are GPL, so their binaries may only be offered that way; every package gets the same
  treatment so no recipe has to remember.

## Licenses

basalt's own files are licensed under either [Apache-2.0](LICENSE-APACHE) or [MIT](LICENSE-MIT),
at your option. A patch under [`patches/`](patches/) is offered under the license of the upstream
project it patches.

Each package is under its upstream project's license, which its recipe names. The package
carries that project's license files as members `doc/<file name>`, and a Rust package also carries
`doc/THIRD-PARTY-NOTICES`, the license files of every crate it is built from. The `doc/` prefix is
nife milestone 918's (a package carries its program's documentation); the member names are
provisional until 918 settles its convention. Every package is published with its source archive
beside it.

## Where basalt is served

calef ruled on 2026-10-12 (UTC). Asked whether `basalt.nifeos.org` should be a VPS running Caddy,
GitHub Pages, Cloudflare, or S3 and CloudFront, he answered *"b"*, GitHub Pages. Asked then how
adoption would be measured, he answered *"Packages on Releases, index on Pages"*. Later the same
day: basalt must not become the organization's Pages site, because `www.nifeos.org` will be its
own site from `nifeos/nifeos.github.io`.

| What | Where | Why |
|---|---|---|
| The index, `rolling/metadata/stand-in-index` | GitHub Pages, the project site of this repository, at its own custom domain `https://basalt.nifeos.org/` | Every nife image names this host and pins its TLS to ISRG Root X1 (nife §250); Pages certificates are Let's Encrypt and chain to X1 |
| The packages, `<stem>.nifepkg` | One GitHub Release per publish, tagged `rolling-<UTC date of the commit>-<short commit>` (provisional) | Each asset's `download_count` is the first adoption signal, per package, version and architecture (nife milestone 576). Nothing identifies a system |
| The index's second address, `https://basalt.crickertech.com/` | A second Pages site, of `nifeos/basalt-backup`'s `pages` branch, which the `publish` workflow's `backup` job replaces with the same files each time | nife §250 clause 6: a second registrable domain, tried when the first stops answering (calef, 2026-10-21 UTC: *"P1: a second Pages site in nifeos for basalt.crickertech.com"*). Pages serves one custom domain per site. It still shares Pages, the organization, this workflow and NS1 with the first |
| The front page, `index.html`, written by `helpers/index_page.py` from [`web/index.html`](web/index.html) | The same Pages site, and `backup` copies it | A plain page, worded for the primary and for the backup, that says what the site is and links the files under `rolling/` as `publish` wrote them, so a link never goes stale. A later section about the distribution is added to the template |
| basalt's own copy of the packages, `rolling/targets/` | The same Pages site | nife §250's amendment of 2026-10-10, clause 9: basalt always keeps a copy under its own `targets/`, tried last. The fallback when the Release cannot be reached, which is not counted |

Each index line names its package's Release asset as a listed location, with the root its
certificate chains to:
`<stem> sha256:<hex> sectigo-root-e46=https://github.com/nifeos/basalt/releases/download/<tag>/<stem>.nifepkg`.
`github.com` chains to Sectigo Public Server Authentication Root E46, not ISRG Root X1. calef ruled
on 2026-10-12 (UTC), answering *"a"* on nifeos/nife#2048, that the index may name that root for a
listed location among the roots an image carries, and that `jig` follows exactly one redirect, held
to ISRG Root X1 and to the public-address rule. That redirect goes to
`release-assets.githubusercontent.com`, which serves the bytes.
The digest decides whether the bytes are believed, wherever they came from. A system-level count
like Debian's popcon or Fedora's countme needs an endpoint whose logs someone reads, and is later
work.

## What calef must do before the first publish

The `publish` job refuses to run until step 3 is done, and says what is missing.

1. In the DNS zone for `nifeos.org` (Netlify DNS, measured 2026-10-13 UTC), add
   `basalt CNAME nifeos.github.io.` and nothing else for that name.
2. Recommended first, so nobody else can claim the name: verify `nifeos.org` for the organization
   (organization Settings, Pages, "Add a domain"; it asks for one TXT record,
   `_github-pages-challenge-nifeos.nifeos.org`).
3. In this repository's Settings, Pages: Source "GitHub Actions"; Custom domain
   `basalt.nifeos.org`; once the certificate is issued, tick "Enforce HTTPS". Do not create
   `nifeos/nifeos.github.io` for this. basalt is a project site, and its custom domain must be set
   here, or once the organization's site takes `www.nifeos.org` this index would be served at
   `www.nifeos.org/basalt`, a name no image carries.
4. Land #12, then #13, then run `packages` on `main` (`gh workflow run packages.yml`) or let the
   next pin bump do it.
5. Check the chain an image will see:
   `openssl s_client -connect basalt.nifeos.org:443 -servername basalt.nifeos.org </dev/null | grep 'i:'`
   ends at `ISRG Root X1`.

## What calef must do for the second address

The `backup` job fails, without holding back `basalt.nifeos.org`, until steps 1 and 2 are done.

1. Give the job its key, so nothing else can push to the second site (run anywhere with `gh`
   signed in as an organization owner):
   `ssh-keygen -t ed25519 -N '' -C 'basalt backup' -f backup_key`, then
   `gh repo deploy-key add backup_key.pub --repo nifeos/basalt-backup --allow-write --title 'basalt publish'`,
   then `gh secret set BACKUP_DEPLOY_KEY --repo nifeos/basalt < backup_key`, then
   `rm backup_key backup_key.pub`.
2. Run `packages` on `main` (`gh workflow run packages.yml --repo nifeos/basalt`). `backup` creates
   the `pages` branch of `nifeos/basalt-backup`, with a `CNAME` naming `basalt.crickertech.com`.
3. Recommended before the DNS record, so nobody else can claim the name: verify `crickertech.com`
   for the organization (organization Settings, Pages, "Add a domain"; one TXT record,
   `_github-pages-challenge-nifeos.crickertech.com`).
4. In the zone for `crickertech.com` (GoDaddy's registration, NS1's name servers), add
   `basalt CNAME nifeos.github.io.` and nothing else for that name.
5. In `nifeos/basalt-backup`'s Settings, Pages: Source "Deploy from a branch", branch `pages`, folder
   `/`; Custom domain `basalt.crickertech.com`; once the certificate is issued, tick "Enforce HTTPS".
6. Check what an image will see: `curl -sS -o /dev/null -w '%{http_code}\n'
   https://basalt.crickertech.com/rolling/metadata/stand-in-index` prints `200`, and
   `openssl s_client -connect basalt.crickertech.com:443 -servername basalt.crickertech.com
   -showcerts </dev/null | grep 'i:'` ends at `ISRG Root X1`.

basalt has no toolchain of its own. It builds each component at the toolchain pin that component's
commit carries.

Every name here is provisional except the ones calef ratified on 2026-10-28 (UTC): the manifest's
file name, its format and its key names. The workflows, the branch `pin/nife` and the Release
tags are still provisional.

Contributing, the gates and reporting a bad package: [CONTRIBUTING.md](CONTRIBUTING.md),
[SECURITY.md](SECURITY.md). Agents start at [AGENTS.md](AGENTS.md).

## EXAMPLES

Pin nife at a specific commit by hand and see whether it passes:

```sh
helpers/pins.py set nife 0123456789abcdef0123456789abcdef01234567
git switch -c pin/try && git commit -am "pin nife at 012345678" && git push -u origin pin/try
gh pr create --fill --draft      # the gate runs on the pull request
```

Ask the pin bump to propose something other than main's head (after it is on `main`):

```sh
gh workflow run pin-bump.yml -f commit=0123456789abcdef0123456789abcdef01234567
```

Ask the recipe bump for one recipe, or for a release other than the newest past the hold:

```sh
gh workflow run recipe-bump.yml -f recipe=ripgrep -f version=15.1.0
helpers/recipe_bump.py plan ripgrep     # what it would propose, read-only
```

Read the current pin:

```sh
$ helpers/pins.py get nife
repository=https://github.com/nifeos/nife
slug=nifeos/nife
commit=e2ee497174609a23288898a355c933d639dda53c
```

## BUGS

- **A change to a pin builds the note tool at the new pin.** Any pull request that moves
  `pins.toml`, and so nife or the record, builds the note tool at the pin it proposes, so a broken
  note tool holds back a nife pin update and a record pin update until it is fixed. That is
  intended: the note tool is built from nife at the pin, so a broken note tool shows on the pull
  request that moves the pin.
- **The base packages enter no published index yet.** `build` skips `recipes/base.toml`, whose
  packages are the pin's own `base-packages` output rather than a program a recipe builds, and the
  `composed` job keeps its repository on its own runner. So nothing yet writes the base into
  `rolling/stand-in-index` or a Release, and an image composed by that job proves basalt builds
  and boots from its own base packages while a `jig install` of one is still served by nife's
  packages. Home: milestone 909 item 2, where the image names basalt's index.
- **The composed job's `test` channel is built per runner and thrown away.** It exists so the
  test image's packages (`fixtures`, `demos` and the test recipes') can be composed without ever
  entering `rolling`; a second consumer of a composed test image rebuilds the base packages for
  itself.
- **The `kernel` package in `rolling` after `base --test` is the test image's.** It is measured
  against the test archive, and on x86_64 its boot file embeds that archive, so `base-image`
  refuses it for a release image. Build without `--test` for a `rolling` that a release image
  composes from.
- **Nothing is published until calef's steps above are done.** Until then the repository lives
  only as a workflow artifact, and the check serves it from nife's test index host.
- **Fetching a Release asset needs a `jig` from nife#2048 or later.** An older `jig` cannot read
  a location that names its root and refuses the whole index. No image has shipped, so nothing is
  stranded, but the pin must reach that nife before the first publish.
- **If GitHub moves `github.com` to a root no image carries, nothing is counted** until an image
  carries it: `jig` passes over the Release and installs from the Pages copy.
- **The index copy `jig` keeps is one page per architecture**, 4,095 bytes. With a listed location
  a line is about 200 bytes, so about twenty packages per architecture fit.
- **A Release is never pruned.** Pages carries only the newest build; old versions stay reachable
  on their Releases. GitHub's documented limits (Pages: a 1 GB site and a soft 100 GB a month;
  Releases: 2 GiB an asset) are recalled, not measured here.
- **Packages build reproducibly, and a recipe records each package's digest.** A recipe's
  `[package_digest]` table holds one SHA-256 per architecture, and `helpers/packages.py build`
  refuses a package that hashes to anything else. The `packages` workflow builds twice, on two
  runners with different checkout, temporary, cargo and rustup paths, and its `reproduce` job fails
  unless the two repositories are byte-identical. A change that moves a package (a recipe, a patch,
  `helpers/packages.py`, or the nife pin) is merged with `helpers/packages.py build <nife> <dir>
  --update-digests`, whose diff is what a reviewer reads. The build runs at one fixed path
  (`/tmp/basalt-build`) because cargo hashes path dependencies outside a workspace into crate
  ids, which orders the program's functions; on macOS `/tmp` is a link, so a package rebuilt there
  does not match one built on Linux. The pin-bump workflow runs `--update-digests` after it moves
  the pin and commits the changed `[package_digest]` lines in the bump pull request (calef,
  2026-10-17 UTC), so a reviewer reads them in that diff. That the bot's digests reproduce is first
  proven on a real bump, by `packages` building it twice.
- **A package's notices stop at its upstream project and its crates.** The standard library and
  nife's C library linked into every program are MIT OR Apache-2.0 (the C library MIT), and their
  notices are not in the package yet.
- **`helpers/packages.py` knows three recipe shapes**, a crate with patched dependencies, C
  files compiled one object each, and a first-party `[[bin]]` of the pinned nife, and each
  carries exactly one program. The C shape unpacks a
  zip and nothing else (no tarballs yet).

- **The gate is one job, so a failing architecture can hide the ones after it.** `script/ci-build
  test` runs the three legs in order in one process. A per-architecture matrix would show each leg's
  status separately at roughly three times the provisioning cost per run.
- **The system test runs a second time for every pin.** nife's merge queue already ran it on the
  same commit. That is the price of the gate existing here before a split needs it here.
- **The bumps depend on the automation App.** Each mints an installation token from
  `AUTOMATION_APP_ID` and `AUTOMATION_APP_KEY`, which the environments `automation` (jobs on `main`)
  and `recipe-build` (jobs on `recipe-build/<name>`) hold, and without them fails before it pushes.
- **`main` has required checks and no merge queue.** The checks CONTRIBUTING.md lists must
  pass on a pull request. The nife bump arms auto-merge on itself; the record bump waits for a
  person or an agent.
- **GitHub suspends scheduled workflows after 60 days with no activity in the repository.** A bump
  pull request nobody merges is not activity.
- **Every run builds QEMU from source, and the gate builds nife's tree cold**, because no job
  restores a cache: release builds that no person reviewed run here (record §328), and a cache
  entry their code planted could make a required check pass falsely. QEMU costs about 4.5 minutes
  per job that boots; the jobs run in parallel, so a run takes about that much longer.
  helpers/tests/test_workflow_caches.py fails the gate if a job gains a cache.
- **Only github.com repositories can be pinned**, because the gate checks out with
  `actions/checkout`.
- **The kept "images" are the test images**, the kernels the system test boots and their program
  archives, not an installable image. A red that fails before the images are built (a host test, a
  compile error) keeps nothing.
