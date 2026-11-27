"""Baseline schema with pgvector, indexes, and Supabase RLS policies.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_baseline"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_ALL_TABLES = [
    "organizations",
    "users",
    "organization_members",
    "cohorts",
    "cohort_members",
    "candidate_profiles",
    "experiences",
    "projects",
    "educations",
    "skills",
    "candidate_skills",
    "job_sources",
    "companies",
    "jobs",
    "discovery_runs",
    "job_requirements",
    "job_matches",
    "applications",
    "application_documents",
    "approvals",
    "application_events",
    "notifications",
    "ai_generations",
]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "organizations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind in ('personal', 'institution')", name="kind_valid"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_organizations"),
    )

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=True),
        sa.Column("telegram_chat_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "organization_members",
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "role in ('owner', 'admin', 'coach', 'candidate')",
            name="role_valid",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_organization_members_organization_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_organization_members_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "user_id", name="pk_organization_members"),
    )
    op.create_index("ix_organization_members_user_id", "organization_members", ["user_id"])

    op.create_table(
        "cohorts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_cohorts_organization_id_organizations",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_cohorts"),
    )
    op.create_index("ix_cohorts_organization_id", "cohorts", ["organization_id"])

    op.create_table(
        "cohort_members",
        sa.Column("cohort_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["cohort_id"],
            ["cohorts.id"],
            name="fk_cohort_members_cohort_id_cohorts",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_cohort_members_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("cohort_id", "user_id", name="pk_cohort_members"),
    )
    op.create_index("ix_cohort_members_user_id", "cohort_members", ["user_id"])

    op.create_table(
        "candidate_profiles",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("headline", sa.Text(), nullable=True),
        sa.Column("location_country", sa.Text(), nullable=True),
        sa.Column("timezone", sa.Text(), nullable=True),
        sa.Column("years_experience", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("seniority", sa.Text(), nullable=True),
        sa.Column("target_roles", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("min_salary_usd", sa.Integer(), nullable=True),
        sa.Column("employment_types", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("links", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("approved_answers", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("profile_embedding", Vector(1536), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_candidate_profiles_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_candidate_profiles"),
        sa.UniqueConstraint("user_id", name="uq_candidate_profiles_user_id"),
    )
    op.create_index("ix_candidate_profiles_user_id", "candidate_profiles", ["user_id"])
    op.execute(
        "CREATE INDEX ix_candidate_profiles_embedding_hnsw ON candidate_profiles "
        "USING hnsw (profile_embedding vector_cosine_ops)"
    )

    op.create_table(
        "experiences",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("company", sa.Text(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("bullets", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("verified", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["candidate_profiles.id"],
            name="fk_experiences_profile_id_candidate_profiles",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_experiences"),
    )
    op.create_index("ix_experiences_profile_id", "experiences", ["profile_id"])

    op.create_table(
        "projects",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("tech", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["candidate_profiles.id"],
            name="fk_projects_profile_id_candidate_profiles",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_projects"),
    )
    op.create_index("ix_projects_profile_id", "projects", ["profile_id"])

    op.create_table(
        "educations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("institution", sa.Text(), nullable=True),
        sa.Column("degree", sa.Text(), nullable=True),
        sa.Column("field", sa.Text(), nullable=True),
        sa.Column("end_year", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["candidate_profiles.id"],
            name="fk_educations_profile_id_candidate_profiles",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_educations"),
    )
    op.create_index("ix_educations_profile_id", "educations", ["profile_id"])

    op.create_table(
        "skills",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_skills"),
        sa.UniqueConstraint("name", name="uq_skills_name"),
    )

    op.create_table(
        "candidate_skills",
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.SmallInteger(), nullable=True),
        sa.CheckConstraint("level between 1 and 5", name="level_range"),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["candidate_profiles.id"],
            name="fk_candidate_skills_profile_id_candidate_profiles",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"],
            ["skills.id"],
            name="fk_candidate_skills_skill_id_skills",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("profile_id", "skill_id", name="pk_candidate_skills"),
    )
    op.create_index("ix_candidate_skills_skill_id", "candidate_skills", ["skill_id"])

    op.create_table(
        "job_sources",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=True),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_job_sources"),
        sa.UniqueConstraint("name", name="uq_job_sources_name"),
    )

    op.create_table(
        "companies",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("website", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_companies"),
    )

    op.create_table(
        "jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("location_text", sa.Text(), nullable=True),
        sa.Column("remote", sa.Boolean(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("description_html", sa.Text(), nullable=True),
        sa.Column("apply_url", sa.Text(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("dedupe_hash", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'active'"), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=True),
        sa.Column(
            "discovered_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_jobs_company_id_companies",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["job_sources.id"],
            name="fk_jobs_source_id_job_sources",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
        sa.UniqueConstraint("dedupe_hash", name="uq_jobs_dedupe_hash"),
        sa.UniqueConstraint("source_id", "external_id", name="uq_jobs_source_external"),
    )
    op.create_index("ix_jobs_company_id", "jobs", ["company_id"])
    op.create_index("ix_jobs_source_id", "jobs", ["source_id"])
    op.execute(
        "CREATE INDEX ix_jobs_embedding_hnsw ON jobs USING hnsw (embedding vector_cosine_ops)"
    )

    op.create_table(
        "discovery_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'running'"), nullable=False),
        sa.Column("fetched_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("new_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("deduped_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("analysed_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("excluded_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("matched_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["job_sources.id"],
            name="fk_discovery_runs_source_id_job_sources",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_discovery_runs"),
    )
    op.create_index("ix_discovery_runs_source_id", "discovery_runs", ["source_id"])

    op.create_table(
        "job_requirements",
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("required_skills", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("nice_skills", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("min_years", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("seniority", sa.Text(), nullable=True),
        sa.Column("allowed_countries", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("work_authorization", sa.Text(), nullable=True),
        sa.Column("employment_type", sa.Text(), nullable=True),
        sa.Column("salary_min_usd", sa.Integer(), nullable=True),
        sa.Column("salary_max_usd", sa.Integer(), nullable=True),
        sa.Column("raw_extraction", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_job_requirements_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("job_id", name="pk_job_requirements"),
    )

    op.create_table(
        "job_matches",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("eligibility", sa.Text(), nullable=False),
        sa.Column("eligibility_reasons", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("score", sa.SmallInteger(), nullable=True),
        sa.Column("band", sa.Text(), nullable=True),
        sa.Column("score_breakdown", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("explanation", postgresql.ARRAY(sa.Text()), nullable=True),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismiss_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "eligibility in ('eligible', 'ineligible', 'review')",
            name="eligibility_valid",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_job_matches_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["candidate_profiles.id"],
            name="fk_job_matches_profile_id_candidate_profiles",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_job_matches"),
        sa.UniqueConstraint("job_id", "profile_id", name="uq_job_matches_job_profile"),
    )
    op.create_index("ix_job_matches_job_id", "job_matches", ["job_id"])
    op.create_index("ix_job_matches_profile_id", "job_matches", ["profile_id"])

    op.create_table(
        "applications",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("match_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'MATCHED'"), nullable=False),
        sa.Column("approved_hash", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["job_matches.id"],
            name="fk_applications_match_id_job_matches",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_applications_organization_id_organizations",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_applications_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_applications"),
        sa.UniqueConstraint("match_id", name="uq_applications_match_id"),
    )
    op.create_index("ix_applications_organization_id", "applications", ["organization_id"])
    op.create_index("ix_applications_user_id", "applications", ["user_id"])

    op.create_table(
        "application_documents",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("content_md", sa.Text(), nullable=True),
        sa.Column("pdf_path", sa.Text(), nullable=True),
        sa.Column("fact_check", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind in ('cv', 'cover_letter')",
            name="kind_valid",
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name="fk_application_documents_application_id_applications",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_application_documents"),
    )
    op.create_index(
        "ix_application_documents_application_id",
        "application_documents",
        ["application_id"],
    )

    op.create_table(
        "approvals",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("documents_hash", sa.Text(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=True),
        sa.Column(
            "approved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name="fk_approvals_application_id_applications",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_approvals_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_approvals"),
    )
    op.create_index("ix_approvals_application_id", "approvals", ["application_id"])
    op.create_index("ix_approvals_user_id", "approvals", ["user_id"])

    op.create_table(
        "application_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("from_status", sa.Text(), nullable=True),
        sa.Column("to_status", sa.Text(), nullable=True),
        sa.Column("actor", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name="fk_application_events_application_id_applications",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_application_events"),
    )
    op.create_index(
        "ix_application_events_application_id",
        "application_events",
        ["application_id"],
    )

    op.create_table(
        "notifications",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_notifications_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notifications"),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])

    op.create_table(
        "ai_generations",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ai_generations"),
    )

    # Enable RLS on every public table (defense in depth for Supabase Data API).
    for table_name in _ALL_TABLES:
        op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")

    # Apply Supabase-compatible RLS policies when auth.uid() is present.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM pg_proc p
                JOIN pg_namespace n ON p.pronamespace = n.oid
                WHERE n.nspname = 'auth' AND p.proname = 'uid'
            ) THEN
                -- users
                CREATE POLICY users_select_own ON users
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = id);
                CREATE POLICY users_update_own ON users
                    FOR UPDATE TO authenticated
                    USING ((select auth.uid()) = id)
                    WITH CHECK ((select auth.uid()) = id);

                -- candidate_profiles
                CREATE POLICY profiles_select_own ON candidate_profiles
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);
                CREATE POLICY profiles_insert_own ON candidate_profiles
                    FOR INSERT TO authenticated
                    WITH CHECK ((select auth.uid()) = user_id);
                CREATE POLICY profiles_update_own ON candidate_profiles
                    FOR UPDATE TO authenticated
                    USING ((select auth.uid()) = user_id)
                    WITH CHECK ((select auth.uid()) = user_id);
                CREATE POLICY profiles_delete_own ON candidate_profiles
                    FOR DELETE TO authenticated
                    USING ((select auth.uid()) = user_id);

                -- profile child tables
                CREATE POLICY experiences_own ON experiences
                    FOR ALL TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = experiences.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    )
                    WITH CHECK (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = experiences.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    );
                CREATE POLICY projects_own ON projects
                    FOR ALL TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = projects.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    )
                    WITH CHECK (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = projects.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    );
                CREATE POLICY educations_own ON educations
                    FOR ALL TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = educations.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    )
                    WITH CHECK (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = educations.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    );
                CREATE POLICY candidate_skills_own ON candidate_skills
                    FOR ALL TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = candidate_skills.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    )
                    WITH CHECK (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = candidate_skills.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    );

                -- job_matches
                CREATE POLICY job_matches_select_own ON job_matches
                    FOR SELECT TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = job_matches.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    );
                CREATE POLICY job_matches_update_own ON job_matches
                    FOR UPDATE TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = job_matches.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    )
                    WITH CHECK (
                        EXISTS (
                            SELECT 1 FROM candidate_profiles cp
                            WHERE cp.id = job_matches.profile_id
                              AND cp.user_id = (select auth.uid())
                        )
                    );

                -- applications & child tables
                CREATE POLICY applications_select_own ON applications
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);
                CREATE POLICY applications_insert_own ON applications
                    FOR INSERT TO authenticated
                    WITH CHECK ((select auth.uid()) = user_id);
                CREATE POLICY applications_update_own ON applications
                    FOR UPDATE TO authenticated
                    USING ((select auth.uid()) = user_id)
                    WITH CHECK ((select auth.uid()) = user_id);

                CREATE POLICY app_docs_select_own ON application_documents
                    FOR SELECT TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM applications a
                            WHERE a.id = application_documents.application_id
                              AND a.user_id = (select auth.uid())
                        )
                    );
                CREATE POLICY approvals_select_own ON approvals
                    FOR SELECT TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM applications a
                            WHERE a.id = approvals.application_id
                              AND a.user_id = (select auth.uid())
                        )
                    );
                CREATE POLICY app_events_select_own ON application_events
                    FOR SELECT TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM applications a
                            WHERE a.id = application_events.application_id
                              AND a.user_id = (select auth.uid())
                        )
                    );

                -- notifications
                CREATE POLICY notifications_select_own ON notifications
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);

                -- organizations & cohorts (visible to members)
                CREATE POLICY orgs_select_member ON organizations
                    FOR SELECT TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM organization_members om
                            WHERE om.organization_id = organizations.id
                              AND om.user_id = (select auth.uid())
                        )
                    );
                CREATE POLICY org_members_select_own ON organization_members
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);
                CREATE POLICY cohorts_select_member ON cohorts
                    FOR SELECT TO authenticated
                    USING (
                        EXISTS (
                            SELECT 1 FROM organization_members om
                            WHERE om.organization_id = cohorts.organization_id
                              AND om.user_id = (select auth.uid())
                        )
                    );
                CREATE POLICY cohort_members_select_own ON cohort_members
                    FOR SELECT TO authenticated
                    USING ((select auth.uid()) = user_id);

                -- read-only catalog tables for signed-in users
                CREATE POLICY skills_select_auth ON skills
                    FOR SELECT TO authenticated USING (true);
                CREATE POLICY companies_select_auth ON companies
                    FOR SELECT TO authenticated USING (true);
                CREATE POLICY jobs_select_auth ON jobs
                    FOR SELECT TO authenticated USING (true);
                CREATE POLICY job_reqs_select_auth ON job_requirements
                    FOR SELECT TO authenticated USING (true);
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    for table_name in reversed(_ALL_TABLES):
        op.drop_table(table_name)
