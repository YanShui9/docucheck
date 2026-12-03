"""Source-bound human reviews and supplier decisions for one procurement task."""

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, String, Table, Text
from sqlalchemy.dialects import mysql


def define_assessments(metadata):
    table = Table(
        "procurement_assessments", metadata,
        Column("id", String(32), primary_key=True),
        Column("case_id", String(32), ForeignKey("cases.id"), nullable=False),
        Column("snapshot_id", String(64)),
        Column("checklist_version_id", String(32)),
        Column("item_binding_version_id", String(32)),
        Column("kind", String(16), nullable=False),
        Column("supplier", String(64), nullable=False),
        Column("criterion_id", String(64)),
        Column("criterion_name", String(120)),
        Column("outcome", String(24), nullable=False),
        Column("reason", Text, nullable=False),
        Column("evidence_json", JSON, nullable=False),
        Column("fact_json", JSON),
        Column("calculated_status", String(32)),
        Column("actor", String(255), nullable=False),
        Column("created_at", DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"), nullable=False),
        mysql_engine="InnoDB",
    )
    Index("ix_assessments_case_created", table.c.case_id, table.c.created_at, table.c.id)
    return table
