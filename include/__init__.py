"""Shared pipeline code (API clients, raw storage, Databricks loaders) imported by DAGs.

Keep logic here and keep DAG files thin: plain functions are easy to test without Airflow.
Mounted at /opt/airflow/include, and PYTHONPATH=/opt/airflow, so DAGs do `from include.x import y`.
"""
