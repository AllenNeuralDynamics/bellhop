# Bellhop

Bellhop is a system designed to manage the transfer of scientific data from experimental computing environments once acquisition is complete. 

See [architecture docs](docs/architecture.md)

## Installation

Run the following in an elevated (**Administrator**) terminal on Windows to install the latest release to `C:\Program Files\AllenInstitute\bellhop`:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://github.com/AllenNeuralDynamics/bellhop/releases/latest/download/install_bellhop.ps1 | iex"
```

To install a specific version (including pre-releases) or customize the target directory with `-InstallDir`, pass parameters to the script:

```powershell
powershell -ExecutionPolicy ByPass -c "& ([scriptblock]::Create((irm https://github.com/AllenNeuralDynamics/bellhop/releases/download/v0.1.0.dev1/install_bellhop.ps1))) -Version v0.1.0.dev1"
```

> [!NOTE]
> GitHub's `/releases/latest/download/` URL only resolves once a stable (non-prerelease) release exists. While only pre-releases are published, use `/releases/download/<tag>/install_bellhop.ps1` instead.

Once installed, run Bellhop with:

```powershell
& "C:\Program Files\AllenInstitute\bellhop\bellhop.exe"
```

### Install and run as a service

The Bellhop CLI includes a `service` section that wraps calls to the `servy-cli` to manage the bellhop service. Run `bellhop service install` to construct a service config json based on the current bellhop settings, load it into servy, and start it. The following commands can be used after `bellhop service ...` to manage the service installation through servy.

| Command             | Description                                                                          |
| ------------------- | ------------------------------------------------------------------------------------ |
| export-servy-config | Export Bellhop's current service configuration to a file or just to console.         |
| install             | Write a Servy JSON service configuration and use it to install Bellhop as a service. |
| make-servy-config   | Write a Servy JSON service configuration based on current bellhop settings           |
| restart             | Restart the Bellhop service.                                                         |
| servy-version       | Display the Servy version information.                                               |
| show                | Show the Bellhop service details.                                                    |
| start               | Start the Bellhop service.                                                           |
| status              | Check the status of the Bellhop service.                                             |
| stop                | Stop the Bellhop service.                                                            |
| ui                  | Open the Servy Manager UI.                                                           |
| uninstall           | Uninstall the Bellhop service.                                                       |


## Usage

Install bellhop on your lab computer on which you're collecting data, and it will run as a service in the background. For each dataset, submit a **Job** detailing the steps to deal with the data (for instance, 1. transfer data to the cloud, 2. notify your LIMS, 3. send an email, 4. delete data off the instrument). This job will get executed by bellhop at the scheduled time. You can open the bellhop UI or query the API to see progress and past/upcoming jobs. 

If there are any errors during the handoff process (like maybe the LIMS handshake goes awry), the job can be tweaked and retried, and it will execute the rest of the job from the failed task.

## Features



## Demo

## Contributing

### Building from source
Bellhop uses pyinstaller to bundle itself as a portable executable.

Install Bun 1.3.11, then run `just build` to compile and build this. Run `just test_exe` for a simple build test or `just run_exe` to run the compiled result.

## Observability

Bellhop sends Loguru application logs and traces over OTLP/gRPC to an opentelemetry collector. Telemetry is enabled by default, with service name `bellhop`.
With no endpoint settings, the exporter defaults to `localhost:4317`.
Bellhop does not install a collector, Loki, Tempo, or Grafana.

- FastAPI requests have spans.
- Each job execution has its own trace, with a `bellhop.job` span and a
  child `bellhop.task` span per task. The job trace is independent of the
  request that submitted it because the job may run later or after a restart.
- Job and task IDs are span attributes. Failed tasks and jobs are marked as
  errors, and task exceptions are recorded.
- Loguru application logs are exported with active trace context, when
  present. The stderr log output also includes trace and span IDs in its
  extra fields while a span is active.

Existing database-backed task logs, including subprocess output, are not
exported by this pipeline. Bellhop does not export metrics through this
setup. Export is buffered; failures and forced termination can lose
telemetry.
