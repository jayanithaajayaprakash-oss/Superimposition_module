"""Module 2: Planned-vs-Actual 3D Flyover Verification Package.

Purpose:
    Deterministic (non-AI) geometric verification pipeline that compares a
    Module 1 planned 3D bridge/flyover baseline mesh against an actual LiDAR
    point cloud to quantify deviations, construction progress, tolerances,
    and survey quality.

Module index:
    config               - Project settings loaded from config.yaml and constants.
    cli                  - Command-line entry point (`python -m src.cli`).
    pipeline             - End-to-end orchestration and artifact archiving.
    geometry             - Shared 3D frames, Rodrigues rotation, slicing, closest points.
    schema_loader        - Planned baseline ingestion, validation, features, dependencies.
    registration_engine  - Multi-format point cloud loading, Kabsch registration, labelling.
    deviation_analyzer   - Clutter filtering, Gauss-Newton fitting, tolerances, profiles.
    quality              - Stage 8 quality scoring, alerts, benchmark, repeatability.
    glb_exporter         - Colour-coded GLB, exaggerated GLB, and deviation heatmap export.
    excel_reporter       - Populates the 10-sheet AEI Excel report template.
    mock_lidar_generator - Synthetic as-built LiDAR generator with ground-truth manifest.
    review               - Append-only, SHA-256 hash-chained human review audit log.
    checks               - Automated per-story sanity checks against pipeline outputs.
    traceability         - Stage 7-8 requirements traceability matrix generator.
"""
