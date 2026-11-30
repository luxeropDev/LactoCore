"""AI assistant: conversations, messages, observability trace

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0003'
down_revision: str | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'ai_conversations',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('state', sa.JSON(), nullable=True),
        sa.Column('message_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ai_conversations_user_id', 'ai_conversations', ['user_id'])
    op.create_index('ix_ai_conversations_updated_at', 'ai_conversations', ['updated_at'])
    op.create_table(
        'ai_messages',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('conversation_id', sa.String(length=36), nullable=False),
        sa.Column('role', sa.String(length=16), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['conversation_id'], ['ai_conversations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_ai_messages_conversation_id', 'ai_messages', ['conversation_id'])
    with op.batch_alter_table('ai_query_logs') as b:
        b.add_column(sa.Column('conversation_id', sa.String(length=36), nullable=True))
        b.add_column(sa.Column('mode', sa.String(length=16), nullable=True))
        b.add_column(sa.Column('skill', sa.String(length=48), nullable=True))
        b.add_column(sa.Column('confidence', sa.Float(), nullable=True))
        b.add_column(sa.Column('provider_used', sa.Boolean(), nullable=True))
        b.add_column(sa.Column('fallback', sa.String(length=64), nullable=True))
        b.add_column(sa.Column('trace', sa.JSON(), nullable=True))
    op.create_index('ix_ai_query_logs_conversation_id', 'ai_query_logs', ['conversation_id'])
    op.create_index('ix_ai_query_logs_skill', 'ai_query_logs', ['skill'])


def downgrade() -> None:
    op.drop_index('ix_ai_query_logs_skill', table_name='ai_query_logs')
    op.drop_index('ix_ai_query_logs_conversation_id', table_name='ai_query_logs')
    with op.batch_alter_table('ai_query_logs') as b:
        for c in ('trace', 'fallback', 'provider_used', 'confidence', 'skill', 'mode', 'conversation_id'):
            b.drop_column(c)
    op.drop_index('ix_ai_messages_conversation_id', table_name='ai_messages')
    op.drop_table('ai_messages')
    op.drop_index('ix_ai_conversations_updated_at', table_name='ai_conversations')
    op.drop_index('ix_ai_conversations_user_id', table_name='ai_conversations')
    op.drop_table('ai_conversations')
