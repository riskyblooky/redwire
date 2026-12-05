"""
search.py — Advanced Global Search

Supports a rich query language:

  bare terms          'SSRF vuln'           full-text AND across all resources
  quoted phrases      '"SQL injection"'     exact phrase match
  boolean ops         'SSRF AND severity:HIGH'   (uppercase only; 'and' is a word)
                      'XSS OR CSRF'
                      'SSRF NOT remediated'
  grouping            'status:open AND (severity:critical OR severity:high)'
  category dorks      'finding:SSRF'        scope to a resource category
                      'asset: engagement:acme'   bare category: scope only
  field dorks         'severity:HIGH'       filter specific model column
                      'status:OPEN'
                      'type:web'
                      'cat:injection'
                      'engagement:acme'     findings/assets/... in that engagement
                      'client:corp'         (with a value these filter; bare, they scope)

Grammar (informal):
  query   = clause (OP clause)*
  clause  = NOT? (group | dork | term)
  group   = '(' query ')'
  dork    = FIELD ':' value
  value   = QUOTED | WORD
  term    = QUOTED | WORD
  OP      = AND | OR   (implicit AND when nothing between terms)
"""

from __future__ import annotations

import re

from utils.listing import contains_pattern
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, cast, false, func, not_, or_, select, String
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.rbac import engagements_with_permission, has_engagement_perm, sees_every_engagement
from models.permission import Permission
from database import get_db
from models.asset import Asset
from models.associations import EngagementAssignment
from models.client import Client
from models.engagement import Engagement
from models.finding import Finding
from models.testcase import TestCase
from models.user import User
from models.vault import VaultItem
from models.note import Note
from models.discussion import Comment, Thread

from schemas.search import SearchResults

router = APIRouter(prefix="/search", tags=["search"])


# ── helpers ─────────────────────────────────────────────────────────────


def _snippet(text: str | None, max_len: int = 300) -> str:
    if not text:
        return ""
    text = text.strip()
    return text[:max_len] + "…" if len(text) > max_len else text


# ── tokenizer ───────────────────────────────────────────────────────────

# All recognized dork fields and the category scoping keywords
_CATEGORY_FIELDS = {"finding", "asset", "testcase", "engagement", "client", "vault"}
_FIELD_DORKS = {"severity", "status", "type", "cat", "engagement", "client"}
# combined for regex
_ALL_FIELDS = _CATEGORY_FIELDS | _FIELD_DORKS

# Operators are uppercase only: "and", "or" and "not" are ordinary words
# (a phrase like "remote code or command" must not turn into an OR).
# Field and category names are case-insensitive. A category name with no
# value ("asset:") scopes the search to that category.
_TOKEN_RE = re.compile(
    r'(?P<LPAREN>\()'
    r'|(?P<RPAREN>\))'
    r'|(?P<AND>\bAND\b)'
    r'|(?P<OR>\bOR\b)'
    r'|(?P<NOT>\bNOT\b)'
    r'|(?P<SCOPE>(?i:' + '|'.join(sorted(_CATEGORY_FIELDS, key=len, reverse=True)) + r'):)(?=\s|\)|$)'
    r'|(?P<DORK>(?i:' + '|'.join(sorted(_ALL_FIELDS, key=len, reverse=True)) + r'):(?:"[^"]*"|\S+))'
    r'|(?P<QUOTED>"[^"]*")'
    r'|(?P<WORD>\S+)'
)


@dataclass
class Token:
    kind: str   # LPAREN RPAREN AND OR NOT SCOPE DORK QUOTED WORD
    value: str


def tokenize(query: str) -> List[Token]:
    tokens: List[Token] = []
    for m in _TOKEN_RE.finditer(query):
        kind = m.lastgroup
        tokens.append(Token(kind=kind, value=m.group()))
    return tokens


# ── AST nodes ───────────────────────────────────────────────────────────

@dataclass
class TextNode:
    term: str       # already lowercased, quotes stripped

@dataclass
class FieldNode:
    field: str      # severity / status / type / cat / engagement / client
    value: str      # lowercased

@dataclass
class CategoryNode:
    category: str   # finding / asset / testcase / vault / client / engagement
    term: str       # the search term within that category

@dataclass
class AndNode:
    children: List[Any]

@dataclass
class OrNode:
    children: List[Any]

@dataclass
class NotNode:
    child: Any


# ── parser ──────────────────────────────────────────────────────────────

class Parser:
    def __init__(self, tokens: List[Token]):
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> Optional[Token]:
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def consume(self, kind: Optional[str] = None) -> Token:
        tok = self.tokens[self.pos]
        if kind and tok.kind != kind:
            raise ValueError(f"Expected {kind}, got {tok.kind!r}: {tok.value!r}")
        self.pos += 1
        return tok

    def at_end(self) -> bool:
        return self.pos >= len(self.tokens)

    def parse(self) -> Any:
        return self._parse_or()

    def _parse_or(self) -> Any:
        left = self._parse_and()
        while self.peek() and self.peek().kind == "OR":
            self.consume("OR")
            right = self._parse_and()
            if isinstance(left, OrNode):
                left.children.append(right)
            else:
                left = OrNode(children=[left, right])
        return left

    def _parse_and(self) -> Any:
        left = self._parse_not()
        while self.peek() and self.peek().kind not in ("OR", "RPAREN") and not self.at_end():
            # explicit AND or implicit (two consecutive non-OR tokens)
            if self.peek().kind == "AND":
                self.consume("AND")
            elif self.peek().kind in ("OR", "RPAREN"):
                break
            else:
                pass  # implicit AND
            right = self._parse_not()
            if isinstance(left, AndNode):
                left.children.append(right)
            else:
                left = AndNode(children=[left, right])
        return left

    def _parse_not(self) -> Any:
        if self.peek() and self.peek().kind == "NOT":
            self.consume("NOT")
            child = self._parse_atom()
            return NotNode(child=child)
        return self._parse_atom()

    def _parse_atom(self) -> Any:
        tok = self.peek()
        if tok is None:
            raise ValueError("Unexpected end of query")

        if tok.kind == "LPAREN":
            self.consume("LPAREN")
            node = self._parse_or()
            if self.peek() and self.peek().kind == "RPAREN":
                self.consume("RPAREN")
            return node

        if tok.kind == "SCOPE":
            self.consume("SCOPE")
            return CategoryNode(category=tok.value[:-1].lower(), term="")

        if tok.kind == "DORK":
            self.consume("DORK")
            # split on first ':'
            colon_idx = tok.value.index(":")
            raw_field = tok.value[:colon_idx].lower()
            raw_value = tok.value[colon_idx + 1:].strip('"').lower()
            # engagement: and client: are both categories and fields; with a
            # value they filter by engagement / client name across every
            # category ("asset: engagement:acme"), bare they scope.
            if raw_field in _CATEGORY_FIELDS and raw_field not in _FIELD_DORKS:
                return CategoryNode(category=raw_field, term=raw_value)
            return FieldNode(field=raw_field, value=raw_value)

        if tok.kind == "QUOTED":
            self.consume("QUOTED")
            return TextNode(term=tok.value.strip('"').lower())

        if tok.kind == "WORD":
            self.consume("WORD")
            return TextNode(term=tok.value.lower())

        # skip unknowns
        self.consume()
        return TextNode(term="")


def parse_query(q: str) -> Any:
    """Parse a search query string into an AST."""
    q = q.strip()
    if not q:
        return None
    try:
        tokens = tokenize(q)
        if not tokens:
            return None
        return Parser(tokens).parse()
    except Exception:  # silent: unparseable query falls back to a plain text search
        # Fallback: treat entire query as a bare text search
        return TextNode(term=q.lower())


def extract_category_scope(node: Any) -> Tuple[Optional[str], Any]:
    """If the top-level node is a single CategoryNode, return (category, TextNode(term)).
    Otherwise return (None, node)."""
    if isinstance(node, CategoryNode):
        return node.category, TextNode(term=node.term)
    return None, node


# ── SQLAlchemy clause builder ────────────────────────────────────────────

def _negate(inner):
    """NOT for a match clause. A column that is NULL makes the match NULL,
    and NOT NULL is NULL too, which drops the row: "NOT x" would hide
    every row with an empty field. Treat no value as no match."""
    return not_(func.coalesce(inner, false()))


def _like(col, term: str):
    """Case-insensitive LIKE on a column for a term."""
    return col.ilike(contains_pattern(term), escape="\\")


def build_finding_clause(node: Any):
    """Walk AST and produce a SQLAlchemy boolean expression for Finding."""
    if node is None:
        return None
    if isinstance(node, TextNode):
        if not node.term:
            return None
        return or_(
            Finding.title.ilike(contains_pattern(node.term), escape="\\"),
            Finding.category.ilike(contains_pattern(node.term), escape="\\"),
            Finding.description.ilike(contains_pattern(node.term), escape="\\"),
            Finding.impact.ilike(contains_pattern(node.term), escape="\\"),
            Finding.technical_details.ilike(contains_pattern(node.term), escape="\\"),
            cast(Finding.custom_fields, String).ilike(contains_pattern(node.term), escape="\\"),
        )
    if isinstance(node, FieldNode):
        if node.field == "severity":
            return func.lower(cast(Finding.severity, String)) == node.value.lower()
        if node.field == "status":
            return func.lower(cast(Finding.status, String)) == node.value.lower()
        if node.field == "cat":
            return Finding.category.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "engagement":
            return Engagement.name.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "client":
            return Engagement.client_name.ilike(contains_pattern(node.value), escape="\\")
        # type / other fields → broad text match
        return or_(
            Finding.title.ilike(contains_pattern(node.value), escape="\\"),
            Finding.description.ilike(contains_pattern(node.value), escape="\\"),
        )
    if isinstance(node, CategoryNode):
        if node.category == "finding":
            return build_finding_clause(TextNode(term=node.term))
        return None  # other category nodes ignored for findings
    if isinstance(node, AndNode):
        clauses = [c for c in (build_finding_clause(ch) for ch in node.children) if c is not None]
        return and_(*clauses) if clauses else None
    if isinstance(node, OrNode):
        clauses = [c for c in (build_finding_clause(ch) for ch in node.children) if c is not None]
        return or_(*clauses) if clauses else None
    if isinstance(node, NotNode):
        inner = build_finding_clause(node.child)
        return _negate(inner) if inner is not None else None
    return None


def build_note_clause(node: Any):
    """Walk AST and produce a SQLAlchemy boolean expression for Note."""
    if node is None:
        return None
    if isinstance(node, TextNode):
        if not node.term:
            return None
        return or_(
            Note.title.ilike(contains_pattern(node.term), escape="\\"),
            Note.content.ilike(contains_pattern(node.term), escape="\\"),
        )
    if isinstance(node, FieldNode):
        if node.field == "engagement":
            return Engagement.name.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "client":
            return Engagement.client_name.ilike(contains_pattern(node.value), escape="\\")
        return or_(
            Note.title.ilike(contains_pattern(node.value), escape="\\"),
            Note.content.ilike(contains_pattern(node.value), escape="\\"),
        )
    if isinstance(node, CategoryNode):
        if node.category == "note":
            return build_note_clause(TextNode(term=node.term))
        return None
    if isinstance(node, AndNode):
        clauses = [c for c in (build_note_clause(ch) for ch in node.children) if c is not None]
        return and_(*clauses) if clauses else None
    if isinstance(node, OrNode):
        clauses = [c for c in (build_note_clause(ch) for ch in node.children) if c is not None]
        return or_(*clauses) if clauses else None
    if isinstance(node, NotNode):
        inner = build_note_clause(node.child)
        return _negate(inner) if inner is not None else None
    return None


def build_comment_clause(node: Any):
    """Walk AST and produce a SQLAlchemy boolean expression for Comment."""
    if node is None:
        return None
    if isinstance(node, TextNode):
        if not node.term:
            return None
        return Comment.content.ilike(contains_pattern(node.term), escape="\\")
    if isinstance(node, FieldNode):
        if node.field == "engagement":
            return Engagement.name.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "client":
            return Engagement.client_name.ilike(contains_pattern(node.value), escape="\\")
        return Comment.content.ilike(contains_pattern(node.value), escape="\\")
    if isinstance(node, CategoryNode):
        if node.category == "comment":
            return build_comment_clause(TextNode(term=node.term))
        return None
    if isinstance(node, AndNode):
        clauses = [c for c in (build_comment_clause(ch) for ch in node.children) if c is not None]
        return and_(*clauses) if clauses else None
    if isinstance(node, OrNode):
        clauses = [c for c in (build_comment_clause(ch) for ch in node.children) if c is not None]
        return or_(*clauses) if clauses else None
    if isinstance(node, NotNode):
        inner = build_comment_clause(node.child)
        return _negate(inner) if inner is not None else None
    return None


# Map a thread's parent entity to its page route for comment deep-links.
_COMMENT_ROUTE = {"finding": "/findings", "testcase": "/testcases", "asset": "/assets"}


def _comment_url(resource_type, resource_id, engagement_id, comment_id):
    rt = (resource_type or "").lower()
    if rt in _COMMENT_ROUTE and resource_id:
        base = f"{_COMMENT_ROUTE[rt]}/{resource_id}?engagementId={engagement_id}"
    else:
        base = f"/engagements/{resource_id or engagement_id}?tab=overview"
    return f"{base}&commentId={comment_id}"


def build_asset_clause(node: Any):
    if node is None:
        return None
    if isinstance(node, TextNode):
        if not node.term:
            return None
        return or_(
            Asset.name.ilike(contains_pattern(node.term), escape="\\"),
            Asset.identifier.ilike(contains_pattern(node.term), escape="\\"),
            Asset.description.ilike(contains_pattern(node.term), escape="\\"),
            Asset.notes.ilike(contains_pattern(node.term), escape="\\"),
            cast(Asset.custom_fields, String).ilike(contains_pattern(node.term), escape="\\"),
        )
    if isinstance(node, FieldNode):
        if node.field == "type":
            return Asset.asset_type.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "engagement":
            return Engagement.name.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "client":
            return Engagement.client_name.ilike(contains_pattern(node.value), escape="\\")
        return or_(
            Asset.name.ilike(contains_pattern(node.value), escape="\\"),
            Asset.identifier.ilike(contains_pattern(node.value), escape="\\"),
        )
    if isinstance(node, CategoryNode):
        if node.category == "asset":
            return build_asset_clause(TextNode(term=node.term))
        return None
    if isinstance(node, AndNode):
        clauses = [c for c in (build_asset_clause(ch) for ch in node.children) if c is not None]
        return and_(*clauses) if clauses else None
    if isinstance(node, OrNode):
        clauses = [c for c in (build_asset_clause(ch) for ch in node.children) if c is not None]
        return or_(*clauses) if clauses else None
    if isinstance(node, NotNode):
        inner = build_asset_clause(node.child)
        return _negate(inner) if inner is not None else None
    return None


def build_engagement_clause(node: Any):
    if node is None:
        return None
    if isinstance(node, TextNode):
        if not node.term:
            return None
        return or_(
            Engagement.name.ilike(contains_pattern(node.term), escape="\\"),
            Engagement.client_name.ilike(contains_pattern(node.term), escape="\\"),
            Engagement.description.ilike(contains_pattern(node.term), escape="\\"),
            cast(Engagement.custom_fields, String).ilike(contains_pattern(node.term), escape="\\"),
        )
    if isinstance(node, FieldNode):
        if node.field == "type":
            return Engagement.engagement_type.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "status":
            return func.lower(cast(Engagement.status, String)) == node.value.lower()
        if node.field == "engagement":
            return Engagement.name.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "client":
            return Engagement.client_name.ilike(contains_pattern(node.value), escape="\\")
        return Engagement.name.ilike(contains_pattern(node.value), escape="\\")
    if isinstance(node, CategoryNode):
        if node.category == "engagement":
            return build_engagement_clause(TextNode(term=node.term))
        return None
    if isinstance(node, AndNode):
        clauses = [c for c in (build_engagement_clause(ch) for ch in node.children) if c is not None]
        return and_(*clauses) if clauses else None
    if isinstance(node, OrNode):
        clauses = [c for c in (build_engagement_clause(ch) for ch in node.children) if c is not None]
        return or_(*clauses) if clauses else None
    if isinstance(node, NotNode):
        inner = build_engagement_clause(node.child)
        return _negate(inner) if inner is not None else None
    return None


def build_testcase_clause(node: Any):
    if node is None:
        return None
    if isinstance(node, TextNode):
        if not node.term:
            return None
        return or_(
            TestCase.title.ilike(contains_pattern(node.term), escape="\\"),
            TestCase.category.ilike(contains_pattern(node.term), escape="\\"),
            TestCase.description.ilike(contains_pattern(node.term), escape="\\"),
            cast(TestCase.custom_fields, String).ilike(contains_pattern(node.term), escape="\\"),
        )
    if isinstance(node, FieldNode):
        if node.field == "cat":
            return TestCase.category.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "engagement":
            return Engagement.name.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "client":
            return Engagement.client_name.ilike(contains_pattern(node.value), escape="\\")
        return TestCase.title.ilike(contains_pattern(node.value), escape="\\")
    if isinstance(node, CategoryNode):
        if node.category == "testcase":
            return build_testcase_clause(TextNode(term=node.term))
        return None
    if isinstance(node, AndNode):
        clauses = [c for c in (build_testcase_clause(ch) for ch in node.children) if c is not None]
        return and_(*clauses) if clauses else None
    if isinstance(node, OrNode):
        clauses = [c for c in (build_testcase_clause(ch) for ch in node.children) if c is not None]
        return or_(*clauses) if clauses else None
    if isinstance(node, NotNode):
        inner = build_testcase_clause(node.child)
        return _negate(inner) if inner is not None else None
    return None


def build_client_clause(node: Any):
    if node is None:
        return None
    if isinstance(node, TextNode):
        if not node.term:
            return None
        return or_(
            Client.name.ilike(contains_pattern(node.term), escape="\\"),
            Client.contact_name.ilike(contains_pattern(node.term), escape="\\"),
            Client.contact_email.ilike(contains_pattern(node.term), escape="\\"),
            Client.description.ilike(contains_pattern(node.term), escape="\\"),
            cast(Client.custom_fields, String).ilike(contains_pattern(node.term), escape="\\"),
        )
    if isinstance(node, FieldNode):
        if node.field == "client":
            return Client.name.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "engagement":
            # Clients with an engagement of that name.
            return Client.id.in_(select(Engagement.client_id).where(Engagement.name.ilike(contains_pattern(node.value), escape="\\")))
        return Client.name.ilike(contains_pattern(node.value), escape="\\")
    if isinstance(node, CategoryNode):
        if node.category == "client":
            return build_client_clause(TextNode(term=node.term))
        return None
    if isinstance(node, AndNode):
        clauses = [c for c in (build_client_clause(ch) for ch in node.children) if c is not None]
        return and_(*clauses) if clauses else None
    if isinstance(node, OrNode):
        clauses = [c for c in (build_client_clause(ch) for ch in node.children) if c is not None]
        return or_(*clauses) if clauses else None
    if isinstance(node, NotNode):
        inner = build_client_clause(node.child)
        return _negate(inner) if inner is not None else None
    return None


def build_vault_clause(node: Any):
    if node is None:
        return None
    if isinstance(node, TextNode):
        if not node.term:
            return None
        return or_(
            VaultItem.name.ilike(contains_pattern(node.term), escape="\\"),
            VaultItem.item_type.ilike(contains_pattern(node.term), escape="\\"),
            VaultItem.description.ilike(contains_pattern(node.term), escape="\\"),
        )
    if isinstance(node, FieldNode):
        if node.field == "type":
            return VaultItem.item_type.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "engagement":
            return Engagement.name.ilike(contains_pattern(node.value), escape="\\")
        if node.field == "client":
            return Engagement.client_name.ilike(contains_pattern(node.value), escape="\\")
        return VaultItem.name.ilike(contains_pattern(node.value), escape="\\")
    if isinstance(node, CategoryNode):
        if node.category == "vault":
            return build_vault_clause(TextNode(term=node.term))
        return None
    if isinstance(node, AndNode):
        clauses = [c for c in (build_vault_clause(ch) for ch in node.children) if c is not None]
        return and_(*clauses) if clauses else None
    if isinstance(node, OrNode):
        clauses = [c for c in (build_vault_clause(ch) for ch in node.children) if c is not None]
        return or_(*clauses) if clauses else None
    if isinstance(node, NotNode):
        inner = build_vault_clause(node.child)
        return _negate(inner) if inner is not None else None
    return None


def _has_category_node(node: Any, category: str) -> bool:
    """Return True if this AST exclusively scopes to a specific category."""
    if isinstance(node, CategoryNode):
        return node.category == category
    return False


def _should_search_category(node: Any, category: str) -> bool:
    """Should we search this resource category given the query?

    We skip a category if the query contains a CategoryNode for a DIFFERENT category,
    but include it if the query has no category constraints or explicitly scopes to it.
    """
    # collect all CategoryNode categories in the AST
    cats = set()
    _collect_categories(node, cats)
    if not cats:
        return True  # no category filtering
    return category in cats


def _collect_categories(node: Any, result: set):
    if isinstance(node, CategoryNode):
        result.add(node.category)
    elif isinstance(node, (AndNode, OrNode)):
        for ch in node.children:
            _collect_categories(ch, result)
    elif isinstance(node, NotNode):
        _collect_categories(node.child, result)


# ── match count helper ───────────────────────────────────────────────────

def _count_matches(fields: dict, terms: List[str]) -> int:
    """Count how many field values contain at least one of the search terms."""
    count = 0
    for val in fields.values():
        if val and any(t in val.lower() for t in terms if t):
            count += 1
    return count


def _extract_text_terms(node: Any) -> List[str]:
    """Collect all TextNode terms from the AST for highlight/match counting."""
    terms = []
    if isinstance(node, TextNode):
        if node.term:
            terms.append(node.term)
    elif isinstance(node, FieldNode):
        terms.append(node.value)
    elif isinstance(node, CategoryNode):
        if node.term:
            terms.append(node.term)
    elif isinstance(node, (AndNode, OrNode)):
        for ch in node.children:
            terms.extend(_extract_text_terms(ch))
    elif isinstance(node, NotNode):
        pass  # don't highlight NOT terms
    return terms


# ── permission helper ────────────────────────────────────────────────────

async def _get_accessible_engagement_ids(user: User, db: AsyncSession) -> Optional[List[str]]:
    if sees_every_engagement(user):
        return None
    result = await db.execute(
        select(EngagementAssignment.engagement_id)
        .where(EngagementAssignment.user_id == user.id)
    )
    return [row[0] for row in result.all()]


# ── endpoint ─────────────────────────────────────────────────────────────

@router.get("", response_model=SearchResults)
async def global_search(
    q: str = Query(..., min_length=1, description=(
        "Boolean search query. Supports: AND, OR, NOT, parentheses, "
        "quoted phrases, field dorks (severity:HIGH, status:OPEN, type:web, "
        "cat:injection, engagement:name, client:name), "
        "and category scoping (finding:, asset:, testcase:, engagement:, client:, vault:)"
    )),
    limit: int = Query(8, ge=1, le=50, description="Max results per category"),
    sort: str = Query("relevance", description="Sort order: relevance | updated"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Advanced boolean search across all accessible resources."""
    ast = parse_query(q)
    text_terms = _extract_text_terms(ast) if ast else []
    accessible_ids = await _get_accessible_engagement_ids(current_user, db)
    viewable_engagements = engagements_with_permission(current_user.id, Permission.ENGAGEMENT_VIEW.value)

    def scope_to_engagements(query, engagement_col, permission: Permission):
        # Membership isn't enough: each category needs the same view
        # permission its own GET does.
        if accessible_ids is not None:
            return query.where(engagement_col.in_(
                engagements_with_permission(current_user.id, permission.value)
            ))
        return query

    # Relevance is ranked here, after the query, so rank a wider window than
    # is returned (else it only reorders the `limit` most recent rows).
    fetch = min(limit * 10, 200) if sort == "relevance" else limit

    results = []

    # ── Engagements ──────────────────────────────────────────────────────
    if _should_search_category(ast, "engagement"):
        clause = build_engagement_clause(ast) if ast else None
        eng_q = select(
            Engagement.id, Engagement.name, Engagement.client_name,
            Engagement.status, Engagement.engagement_type, Engagement.description,
            Engagement.scope,
        )
        if clause is not None:
            eng_q = eng_q.where(clause)
        if accessible_ids is not None:
            # The engagements the caller may open (role grant or view-all);
            # assignment alone missed view-all users, who could open any
            # engagement but not find one by name.
            eng_q = eng_q.where(Engagement.id.in_(viewable_engagements))
        if sort == "relevance":
            eng_q = eng_q.order_by(Engagement.updated_at.desc())
        else:
            eng_q = eng_q.order_by(Engagement.updated_at.desc())
        eng_q = eng_q.limit(fetch)
        rows = (await db.execute(eng_q)).all()
        items = []
        for row in rows:
            fields = {
                "Name": row.name or "",
                "Client": row.client_name or "",
                "Description": _snippet(row.description),
                "Scope": _snippet(row.scope, 200),
            }
            items.append({
                "id": row.id,
                "title": row.name,
                "subtitle": f"{row.client_name} · {row.engagement_type}",
                "status": row.status.value if row.status else None,
                "description": _snippet(row.description),
                "fields": fields,
                "url": f"/engagements/{row.id}",
                "match_count": _count_matches(fields, text_terms),
            })
        if sort == "relevance":
            items.sort(key=lambda x: x["match_count"], reverse=True)
        items = items[:limit]
        if items:
            results.append({"category": "engagements", "items": items})

    # ── Findings ─────────────────────────────────────────────────────────
    if _should_search_category(ast, "finding"):
        clause = build_finding_clause(ast) if ast else None
        find_q = select(
            Finding.id, Finding.title, Finding.category, Finding.severity,
            Finding.status, Finding.engagement_id,
            Engagement.name.label("engagement_name"), Engagement.client_name,
            Finding.description, Finding.impact,
        ).join(Engagement, Finding.engagement_id == Engagement.id)
        if clause is not None:
            find_q = find_q.where(clause)
        find_q = scope_to_engagements(find_q, Finding.engagement_id, Permission.FINDING_VIEW)
        find_q = find_q.order_by(Finding.updated_at.desc()).limit(fetch)
        rows = (await db.execute(find_q)).all()
        items = []
        for row in rows:
            fields = {
                "Title": row.title or "",
                "Category": row.category or "",
                "Description": _snippet(row.description),
                "Impact": _snippet(row.impact, 200),
                "Engagement": row.engagement_name or "",
            }
            items.append({
                "id": row.id,
                "title": row.title,
                "subtitle": f"{row.severity.value if row.severity else ''} · {row.category or 'Uncategorized'}",
                "status": row.status or None,
                "description": _snippet(row.description),
                "fields": fields,
                "engagement_name": row.engagement_name,
                "url": f"/findings/{row.id}?engagementId={row.engagement_id}",
                "match_count": _count_matches(fields, text_terms),
            })
        if sort == "relevance":
            items.sort(key=lambda x: x["match_count"], reverse=True)
        items = items[:limit]
        if items:
            results.append({"category": "findings", "items": items})

    # ── Assets ───────────────────────────────────────────────────────────
    if _should_search_category(ast, "asset"):
        clause = build_asset_clause(ast) if ast else None
        asset_q = select(
            Asset.id, Asset.name, Asset.identifier, Asset.asset_type,
            Asset.engagement_id, Engagement.name.label("engagement_name"),
            Asset.description, Asset.notes,
        ).join(Engagement, Asset.engagement_id == Engagement.id)
        if clause is not None:
            asset_q = asset_q.where(clause)
        asset_q = scope_to_engagements(asset_q, Asset.engagement_id, Permission.ASSET_VIEW)
        asset_q = asset_q.order_by(Asset.updated_at.desc()).limit(fetch)
        rows = (await db.execute(asset_q)).all()
        items = []
        for row in rows:
            fields = {
                "Name": row.name or "",
                "Identifier": row.identifier or "",
                "Type": row.asset_type or "",
                "Description": _snippet(row.description),
                "Notes": _snippet(row.notes, 200),
            }
            items.append({
                "id": row.id,
                "title": row.name,
                "subtitle": f"{row.identifier} · {row.asset_type}",
                "description": _snippet(row.description),
                "fields": fields,
                "engagement_name": row.engagement_name,
                "url": f"/assets/{row.id}",
                "match_count": _count_matches(fields, text_terms),
            })
        if sort == "relevance":
            items.sort(key=lambda x: x["match_count"], reverse=True)
        items = items[:limit]
        if items:
            results.append({"category": "assets", "items": items})

    # ── Test Cases ───────────────────────────────────────────────────────
    if _should_search_category(ast, "testcase"):
        clause = build_testcase_clause(ast) if ast else None
        tc_q = select(
            TestCase.id, TestCase.title, TestCase.category,
            TestCase.is_executed, TestCase.is_successful,
            TestCase.engagement_id, Engagement.name.label("engagement_name"),
            TestCase.description,
        ).join(Engagement, TestCase.engagement_id == Engagement.id)
        if clause is not None:
            tc_q = tc_q.where(clause)
        tc_q = scope_to_engagements(tc_q, TestCase.engagement_id, Permission.TESTCASE_VIEW)
        tc_q = tc_q.order_by(TestCase.updated_at.desc()).limit(fetch)
        rows = (await db.execute(tc_q)).all()
        items = []
        for row in rows:
            status_label = "Not Executed"
            if row.is_executed:
                status_label = "Pass" if row.is_successful else "Fail"
            fields = {
                "Title": row.title or "",
                "Category": row.category or "",
                "Description": _snippet(row.description),
            }
            items.append({
                "id": row.id,
                "title": row.title,
                "subtitle": f"{row.category} · {status_label}",
                "description": _snippet(row.description),
                "fields": fields,
                "engagement_name": row.engagement_name,
                "url": f"/engagements/{row.engagement_id}?tab=testcases",
                "match_count": _count_matches(fields, text_terms),
            })
        if sort == "relevance":
            items.sort(key=lambda x: x["match_count"], reverse=True)
        items = items[:limit]
        if items:
            results.append({"category": "testcases", "items": items})

    # ── Clients ──────────────────────────────────────────────────────────
    if _should_search_category(ast, "client"):
        clause = build_client_clause(ast) if ast else None
        client_q = select(
            Client.id, Client.name, Client.contact_name,
            Client.contact_email, Client.description,
        )
        if clause is not None:
            client_q = client_q.where(clause)
        # GHSA-h52c-fq68-j82x: confine non-admins to clients reachable through
        # the engagements they may view (role grant or the view-all tier).
        if accessible_ids is not None:
            client_q = client_q.where(
                Client.id.in_(
                    select(Engagement.client_id).where(Engagement.id.in_(viewable_engagements))
                )
            )
        client_q = client_q.order_by(Client.name).limit(fetch)
        rows = (await db.execute(client_q)).all()
        items = []
        for row in rows:
            subtitle_parts = [p for p in [row.contact_name, row.contact_email] if p]
            fields = {
                "Name": row.name or "",
                "Contact": row.contact_name or "",
                "Email": row.contact_email or "",
                "Description": _snippet(row.description),
            }
            items.append({
                "id": row.id,
                "title": row.name,
                "subtitle": " · ".join(subtitle_parts) if subtitle_parts else "No contact info",
                "description": _snippet(row.description),
                "fields": fields,
                "url": "/clients",
                "match_count": _count_matches(fields, text_terms),
            })
        if sort == "relevance":
            items.sort(key=lambda x: x["match_count"], reverse=True)
        items = items[:limit]
        if items:
            results.append({"category": "clients", "items": items})

    # ── Vault ────────────────────────────────────────────────────────────
    # GHSA-h52c-fq68-j82x: reduce non-admin scope to engagements where the
    # caller actually holds VAULT_VIEW (engagement membership alone is not
    # sufficient — the dedicated vault router enforces this).
    vault_eids = accessible_ids
    if vault_eids is not None:
        vault_eids = [
            eid for eid in vault_eids
            if await has_engagement_perm(current_user, eid, Permission.VAULT_VIEW, db)
        ]
    if _should_search_category(ast, "vault") and (vault_eids is None or vault_eids):
        clause = build_vault_clause(ast) if ast else None
        vault_q = select(
            VaultItem.id, VaultItem.name, VaultItem.item_type,
            VaultItem.engagement_id, Engagement.name.label("engagement_name"),
            VaultItem.description,
        ).join(Engagement, VaultItem.engagement_id == Engagement.id)
        if clause is not None:
            vault_q = vault_q.where(clause)
        if vault_eids is not None:
            vault_q = vault_q.where(VaultItem.engagement_id.in_(vault_eids))
        vault_q = vault_q.limit(fetch)
        rows = (await db.execute(vault_q)).all()
        items = []
        for row in rows:
            fields = {
                "Name": row.name or "",
                "Type": row.item_type or "",
                "Description": _snippet(row.description),
            }
            items.append({
                "id": row.id,
                "title": row.name,
                "subtitle": row.item_type,
                "description": _snippet(row.description),
                "fields": fields,
                "engagement_name": row.engagement_name,
                "url": f"/engagements/{row.engagement_id}?tab=vault",
                "match_count": _count_matches(fields, text_terms),
            })
        if sort == "relevance":
            items.sort(key=lambda x: x["match_count"], reverse=True)
        items = items[:limit]
        if items:
            results.append({"category": "vault", "items": items})

    # ── Notes ────────────────────────────────────────────────────────────
    if _should_search_category(ast, "note"):
        clause = build_note_clause(ast) if ast else None
        note_q = select(
            Note.id, Note.title, Note.content, Note.engagement_id,
            Engagement.name.label("engagement_name"), Engagement.client_name,
        ).join(Engagement, Note.engagement_id == Engagement.id)
        if clause is not None:
            note_q = note_q.where(clause)
        note_q = scope_to_engagements(note_q, Note.engagement_id, Permission.NOTE_VIEW)
        note_q = note_q.order_by(Note.updated_at.desc()).limit(fetch)
        rows = (await db.execute(note_q)).all()
        items = []
        for row in rows:
            fields = {
                "Title": row.title or "",
                "Content": _snippet(row.content),
                "Engagement": row.engagement_name or "",
            }
            items.append({
                "id": row.id,
                "title": row.title or "Untitled note",
                "subtitle": row.engagement_name or "",
                "description": _snippet(row.content),
                "fields": fields,
                "engagement_name": row.engagement_name,
                "url": f"/engagements/{row.engagement_id}?tab=notes&noteId={row.id}",
                "match_count": _count_matches(fields, text_terms),
            })
        if sort == "relevance":
            items.sort(key=lambda x: x["match_count"], reverse=True)
        items = items[:limit]
        if items:
            results.append({"category": "notes", "items": items})

    # ── Comments ─────────────────────────────────────────────────────────
    if _should_search_category(ast, "comment"):
        clause = build_comment_clause(ast) if ast else None
        comment_q = select(
            Comment.id, Comment.content, Comment.thread_id,
            Thread.resource_type, Thread.resource_id, Thread.title.label("thread_title"),
            Thread.engagement_id,
            Engagement.name.label("engagement_name"), Engagement.client_name,
        ).join(Thread, Comment.thread_id == Thread.id).join(Engagement, Thread.engagement_id == Engagement.id)
        if clause is not None:
            comment_q = comment_q.where(clause)
        comment_q = scope_to_engagements(comment_q, Thread.engagement_id, Permission.DISCUSSION_VIEW)
        comment_q = comment_q.order_by(Comment.created_at.desc()).limit(fetch)
        rows = (await db.execute(comment_q)).all()
        items = []
        for row in rows:
            fields = {
                "Comment": _snippet(row.content),
                "Thread": row.thread_title or "",
                "Engagement": row.engagement_name or "",
            }
            items.append({
                "id": row.id,
                "title": _snippet(row.content, 80) or "(empty comment)",
                "subtitle": f"in “{row.thread_title}”" if row.thread_title else "",
                "description": _snippet(row.content),
                "fields": fields,
                "engagement_name": row.engagement_name,
                "url": _comment_url(row.resource_type, row.resource_id, row.engagement_id, row.id),
                "match_count": _count_matches(fields, text_terms),
            })
        if sort == "relevance":
            items.sort(key=lambda x: x["match_count"], reverse=True)
        items = items[:limit]
        if items:
            results.append({"category": "comments", "items": items})

    return {
        "query": q,
        "parsed_terms": text_terms,
        "results": results,
        "total": sum(len(cat["items"]) for cat in results),
    }
