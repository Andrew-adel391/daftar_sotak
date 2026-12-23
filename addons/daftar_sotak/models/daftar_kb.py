import base64
import json
import logging
import os

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError

from ..services import kb_rag

_logger = logging.getLogger(__name__)


def get_configured_embedding_dim():
    """Read GEMINI_EMBEDDING_DIM from environment (matches gemini-embedding-2 output_dimensionality)."""
    raw = os.environ.get("GEMINI_EMBEDDING_DIM", "1536")
    try:
        dim = int(raw)
    except (TypeError, ValueError):
        dim = 1536
    if dim < 128 or dim > 3072:
        raise ValueError(
            f"GEMINI_EMBEDDING_DIM={dim} is outside gemini-embedding-2 supported range (128..3072)."
        )
    return dim


class DaftarKbDocument(models.Model):
    _name = "daftar.kb.document"
    _description = "Veterinary Knowledge Base Document (مستند قاعدة المعرفة)"
    _inherit = ["mail.thread"]
    _order = "create_date desc, id desc"

    title = fields.Char(string="Document Title / عنوان المستند", required=True, tracking=True)
    doc_type = fields.Selection(
        [
            ("sop", "SOP / إجراء تشغيل قياسي"),
            ("biosecurity", "Biosecurity Protocol / بروتوكول أمان حيوي"),
            ("vaccine_leaflet", "Vaccine Leaflet / نشرة لقاح"),
            ("nutrition_guide", "Nutrition Guide / دليل تغذية"),
            ("veterinary_protocol", "Veterinary Protocol / بروتوكول بيطري"),
            ("other", "Other / أخرى"),
        ],
        string="Document Type / نوع المستند",
        default="sop",
        required=True,
    )
    scope = fields.Selection(
        [
            ("global", "Global (All Authorized Users) / عام"),
            ("farm_specific", "Farm-Specific / خاص بمزرعة"),
        ],
        string="Visibility Scope / نطاق الظهور",
        default="farm_specific",
        required=True,
        index=True,
    )
    farm_id = fields.Many2one(
        "daftar.farm",
        string="Farm / المزرعة",
        ondelete="cascade",
        index=True,
    )
    uploaded_by = fields.Many2one(
        "res.users",
        string="Uploaded By / رُفع بواسطة",
        default=lambda self: self.env.user,
        required=True,
        readonly=True,
    )
    is_vet_approved = fields.Boolean(
        string="Approved by Vet / معتمد بيطرياً",
        default=False,
        tracking=True,
        help="Required before vets may view quoted drug names or doses cited from this document.",
    )
    approved_by_vet_id = fields.Many2one(
        "res.users",
        string="Approved By / معتمد بواسطة",
        readonly=True,
    )
    approved_at = fields.Datetime(string="Approved At / تاريخ الاعتماد", readonly=True)
    file_attachment_id = fields.Many2one(
        "ir.attachment",
        string="Source File / الملف المصدر",
        ondelete="set null",
    )
    raw_text_content = fields.Text(
        string="Extracted / Manual Text Content",
        help="Optional text source when indexing without a binary attachment (use ---PAGE--- to separate pages).",
    )
    page_count = fields.Integer(string="Pages / عدد الصفحات", default=0)
    index_status = fields.Selection(
        [
            ("pending", "Pending Indexing / بانتظار الفهرسة"),
            ("indexed", "Indexed / مفهرس"),
            ("error", "Indexing Error / خطأ في الفهرسة"),
        ],
        string="Index Status / حالة الفهرسة",
        default="pending",
        required=True,
    )
    index_error = fields.Text(string="Index Error")
    chunk_ids = fields.One2many("daftar.kb.chunk", "document_id", string="Chunks / المقاطع")
    is_demo_data = fields.Boolean(string="Synthetic Demo Data / بيانات تجريبية", default=False)
    active = fields.Boolean(default=True)

    @api.constrains("scope", "farm_id")
    def _check_scope_farm(self):
        for rec in self:
            if rec.scope == "farm_specific" and not rec.farm_id:
                raise ValidationError(
                    _("Farm-specific documents must specify a farm. / المستند الخاص بمزرعة يجب ربطه بمزرعة.")
                )
            if rec.scope == "global" and rec.farm_id:
                raise ValidationError(
                    _("Global documents must not be tied to a single farm. / المستند العام لا يُربط بمزرعة محددة.")
                )

    def action_vet_approve_document(self):
        if not (
            self.env.user.has_group("daftar_sotak.group_daftar_vet")
            or self.env.user.has_group("daftar_sotak.group_daftar_admin")
            or self.env.su
        ):
            raise AccessError(
                _("Only a veterinarian or administrator can approve knowledge base documents.")
            )
        self.write(
            {
                "is_vet_approved": True,
                "approved_by_vet_id": self.env.user.id,
                "approved_at": fields.Datetime.now(),
            }
        )
        return True

    def action_index_document(self, embed_fn=None):
        """Extract page-numbered chunks from attachment or raw_text_content and store pgvector embeddings."""
        dim = get_configured_embedding_dim()
        embed_model = os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-2")

        for doc in self:
            doc.check_access("write")
            try:
                pages = []
                if doc.file_attachment_id and doc.file_attachment_id.datas:
                    raw_bytes = base64.b64decode(doc.file_attachment_id.datas)
                    pages = kb_rag.extract_pages_from_bytes(
                        raw_bytes,
                        filename=doc.file_attachment_id.name or "",
                        mimetype=doc.file_attachment_id.mimetype or "",
                    )
                elif doc.raw_text_content:
                    pages = kb_rag.extract_pages_from_text(doc.raw_text_content)

                if not pages:
                    doc.write(
                        {
                            "index_status": "error",
                            "index_error": "لم يتم العثور على نص قابل للاستخراج في الملف أو المحتوى.",
                            "page_count": 0,
                        }
                    )
                    continue

                chunk_specs = kb_rag.chunk_pages(pages)
                if not chunk_specs:
                    doc.write(
                        {
                            "index_status": "error",
                            "index_error": "تعذر تقسيم النص إلى مقاطع قابلة للفهرسة.",
                            "page_count": len(pages),
                        }
                    )
                    continue

                # Replace existing chunks cleanly
                doc.chunk_ids.unlink()
                created_chunks = self.env["daftar.kb.chunk"].create(
                    [
                        {
                            "document_id": doc.id,
                            "page_number": spec["page_number"],
                            "chunk_index": spec["chunk_index"],
                            "content": spec["content"],
                            "token_count": spec["token_count"],
                            "embedding_model": embed_model,
                            "embedding_dim": dim,
                        }
                        for spec in chunk_specs
                    ]
                )

                texts = [c.content for c in created_chunks]
                if embed_fn is not None:
                    vectors = embed_fn(texts, task_type="RETRIEVAL_DOCUMENT", output_dim=dim)
                else:
                    vectors = kb_rag.embed_texts(
                        texts,
                        model_name=embed_model,
                        output_dim=dim,
                        task_type="RETRIEVAL_DOCUMENT",
                    )

                embedding_note = ""
                if vectors and len(vectors) == len(created_chunks):
                    for chunk_rec, vec in zip(created_chunks, vectors):
                        if len(vec) != dim:
                            raise ValidationError(
                                _("Embedding dimension mismatch: expected %s, got %s.") % (dim, len(vec))
                            )
                        vec_literal = kb_rag.format_pgvector(kb_rag.normalize_vector(vec))
                        self.env.cr.execute(
                            "UPDATE daftar_kb_chunk SET embedding = %s::vector WHERE id = %s",
                            (vec_literal, chunk_rec.id),
                        )
                else:
                    embedding_note = (
                        "تمت فهرسة المقاطع نصياً بنجاح (تضمينات pgvector المتجهية ستُحدّث تلقائياً عند ضبط GEMINI_API_KEY)."
                    )

                doc.write(
                    {
                        "page_count": max(p for p, _ in pages),
                        "index_status": "indexed",
                        "index_error": embedding_note,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                _logger.exception("Failed indexing KB document %s: %s", doc.id, exc)
                doc.write(
                    {
                        "index_status": "error",
                        "index_error": str(exc),
                    }
                )
        return True

    @api.model
    def _resolve_caller_role(self):
        user = self.env.user
        if self.env.su or user.has_group("daftar_sotak.group_daftar_admin"):
            return "admin"
        if user.has_group("daftar_sotak.group_daftar_vet"):
            return "vet"
        return "farmer"

    @api.model
    def _answer_flock_numbers_from_db(self, question, farm_id=None, flock_id=None):
        """Answer flock/farm number questions strictly from deterministic ORM DB queries (NEVER RAG)."""
        flock_domain = [("state", "=", "active")]
        if flock_id:
            flock_domain = [("id", "=", int(flock_id))]
        elif farm_id:
            flock_domain.append(("farm_id", "=", int(farm_id)))

        flocks = self.env["daftar.flock"].search(flock_domain, order="start_date desc, id desc", limit=5)
        if not flocks:
            flocks = self.env["daftar.flock"].search(
                [("farm_id", "=", int(farm_id))] if farm_id else [],
                order="start_date desc, id desc",
                limit=5,
            )

        if not flocks:
            return (
                "أرقام من قاعدة البيانات: لا توجد دورات مسجلة ضمن نطاق صلاحيتك حالياً.",
                [],
            )

        lines = [
            "أرقام مباشرة من قاعدة البيانات (سجلات مؤكدة فقط — غير مستخرجة من المستندات):",
            "",
        ]
        for fl in flocks:
            latest_log = self.env["daftar.daily.log"].search(
                [("flock_id", "=", fl.id), ("state", "=", "confirmed")],
                order="entry_date desc, id desc",
                limit=1,
            )
            open_alerts = self.env["daftar.alert"].search_count(
                [("flock_id", "=", fl.id), ("state", "in", ["open", "acknowledged"])]
            )
            mort_pct = (
                round((fl.total_confirmed_mortality / fl.initial_bird_count) * 100.0, 2)
                if fl.initial_bird_count
                else 0.0
            )
            summary = (
                f"• {fl.name} ({fl.farm_id.name} / {fl.house_id.name}) — "
                f"العمر: {fl.age_days} يوم | الحي الحالي: {fl.current_bird_count:,} من {fl.initial_bird_count:,} "
                f"| إجمالي النافق المؤكد: {fl.total_confirmed_mortality:,} ({mort_pct}%) "
                f"| التنبيهات المفتوحة: {open_alerts}"
            )
            if latest_log:
                parts = []
                if latest_log.mortality_provided:
                    parts.append(f"نافق {latest_log.mortality}")
                if latest_log.feed_provided:
                    parts.append(f"علف {latest_log.feed_kg_normalized:.1f} كجم")
                if latest_log.water_provided:
                    parts.append(f"مياه {latest_log.water_liters:.0f} لتر")
                if latest_log.temperature_provided:
                    parts.append(f"حرارة {latest_log.temperature_c:.1f}°م")
                summary += f" | آخر سجل مؤكد ({latest_log.entry_date}): " + ("، ".join(parts) if parts else "بدون أرقام")
            lines.append(summary)

        return "\n".join(lines), []

    @api.model
    def _retrieve_scoped_chunks(
        self,
        question,
        farm_id=None,
        approved_only=False,
        top_k=4,
        embed_fn=None,
    ):
        """Retrieve relevant chunks strictly within caller's Odoo ir.rule visibility."""
        domain = [("document_id.index_status", "=", "indexed")]
        if approved_only:
            domain.append(("is_vet_approved", "=", True))
        if farm_id:
            domain.extend(["|", ("scope", "=", "global"), ("farm_id", "=", int(farm_id))])

        # Search through ORM so ir.rule enforces farm/global isolation automatically
        visible_chunks = self.env["daftar.kb.chunk"].search(domain)
        if not visible_chunks:
            return []

        visible_ids = visible_chunks.ids
        dim = get_configured_embedding_dim()
        embed_model = os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-2")

        # Optional vector similarity via pgvector <=>
        vector_scores = {}
        query_vecs = None
        if embed_fn is not None:
            query_vecs = embed_fn([question], task_type="RETRIEVAL_QUERY", output_dim=dim)
        else:
            query_vecs = kb_rag.embed_texts(
                [question],
                model_name=embed_model,
                output_dim=dim,
                task_type="RETRIEVAL_QUERY",
            )

        if query_vecs and len(query_vecs) == 1 and len(query_vecs[0]) == dim:
            q_lit = kb_rag.format_pgvector(kb_rag.normalize_vector(query_vecs[0]))
            self.env.cr.execute(
                """
                SELECT id, 1.0 - (embedding <=> %s::vector) AS cosine_sim
                FROM daftar_kb_chunk
                WHERE id = ANY(%s)
                  AND embedding IS NOT NULL
                ORDER BY embedding <=> %s::vector ASC
                LIMIT %s
                """,
                (q_lit, visible_ids, q_lit, max(top_k * 3, 12)),
            )
            for row_id, sim in self.env.cr.fetchall():
                if sim is not None:
                    vector_scores[int(row_id)] = max(0.0, float(sim))

        scored = []
        for ch in visible_chunks:
            lex = kb_rag.lexical_relevance_score(question, ch.content)
            vec_sim = vector_scores.get(ch.id)
            if vec_sim is not None:
                # Combine cosine similarity + lexical signal for robust Arabic/English retrieval
                combined = (0.70 * vec_sim) + (0.30 * lex)
                min_ok = (vec_sim >= 0.45) or (lex >= 0.35)
            else:
                combined = lex
                min_ok = lex >= 0.18

            if min_ok and combined > 0.0:
                scored.append(
                    {
                        "chunk_id": ch.id,
                        "document_id": ch.document_id.id,
                        "document_title": ch.document_id.title,
                        "page_number": ch.page_number,
                        "is_vet_approved": bool(ch.is_vet_approved),
                        "content": ch.content,
                        "score": combined,
                        "vector_sim": vec_sim,
                        "lexical_score": lex,
                    }
                )

        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:top_k]

    @api.model
    def ask_knowledge_base(
        self,
        question,
        farm_id=None,
        flock_id=None,
        embed_fn=None,
        generate_fn=None,
    ):
        """Strict RAG + DB routing + role-based drug/dose safety enforcement with full audit log."""
        q_clean = (question or "").strip()
        if not q_clean:
            raise ValidationError(_("Please enter a question. / يرجى كتابة سؤالك أولاً."))

        role = self._resolve_caller_role()
        is_drug_q = kb_rag.is_drug_or_dose_query(q_clean)
        is_metrics_q = kb_rag.is_flock_metrics_query(q_clean)

        answered_from_kb = False
        safety_refusal = False
        quoted_drug_shown = False
        source_type = "kb_rag"
        citations = []
        answer = ""

        # RULE 1: Farmers NEVER receive drug, medication, treatment, or dosage answers.
        if role == "farmer" and is_drug_q:
            source_type = "safety_refusal"
            safety_refusal = True
            answer = kb_rag.FARMER_DRUG_REFUSAL_AR

        # RULE 2: Flock / farm numbers ALWAYS come from DB queries, NEVER RAG.
        elif is_metrics_q and not is_drug_q:
            source_type = "database"
            answer, citations = self._answer_flock_numbers_from_db(
                q_clean, farm_id=farm_id, flock_id=flock_id
            )

        # RULE 3: Vet/Admin drug/dose queries -> ONLY verbatim quotes from vet-approved documents.
        # RULE 3: Vet/Admin drug/dose queries -> ONLY verbatim quotes from vet-approved documents.
        elif role in ("vet", "admin") and is_drug_q:
            chunks = self._retrieve_scoped_chunks(
                q_clean,
                farm_id=farm_id,
                approved_only=True,
                top_k=3,
                embed_fn=embed_fn,
            )
            chunks = [c for c in chunks if kb_rag.is_drug_or_dose_query(c["content"])]

            if not chunks:
                source_type = "safety_refusal"
                safety_refusal = True
                answer = kb_rag.VET_UNAPPROVED_DRUG_REFUSAL_AR
            else:
                citations = kb_rag.build_citations_from_chunks(chunks)
                answer = kb_rag.format_vet_verbatim_drug_answer(citations)
                answered_from_kb = True
                quoted_drug_shown = True
                source_type = "kb_rag"

        # RULE 4: General document Q&A -> ONLY from uploaded documents with doc title + page citations.
        else:
            chunks = self._retrieve_scoped_chunks(
                q_clean,
                farm_id=farm_id,
                approved_only=False,
                top_k=4,
                embed_fn=embed_fn,
            )
            # Extra defense-in-depth: never surface drug/dose chunks to a farmer
            if role == "farmer":
                safe_chunks = [c for c in chunks if not kb_rag.is_drug_or_dose_query(c["content"])]
                if chunks and not safe_chunks:
                    source_type = "safety_refusal"
                    safety_refusal = True
                    answer = kb_rag.FARMER_DRUG_REFUSAL_AR
                    chunks = []
                else:
                    chunks = safe_chunks

            if not safety_refusal:
                if not chunks:
                    source_type = "no_evidence"
                    answer = kb_rag.NO_EVIDENCE_REFUSAL_AR
                else:
                    citations = kb_rag.build_citations_from_chunks(chunks)
                    answer = kb_rag.synthesize_grounded_answer_with_gemini(
                        question=q_clean,
                        citations=citations,
                        user_role=role,
                        generate_fn=generate_fn,
                    )
                    if answer == kb_rag.FARMER_DRUG_REFUSAL_AR:
                        safety_refusal = True
                        source_type = "safety_refusal"
                        citations = []
                    else:
                        answered_from_kb = True
                        source_type = "kb_rag"

        log_rec = self.env["daftar.kb.query.log"].create(
            {
                "user_id": self.env.user.id,
                "user_role": role,
                "farm_id": int(farm_id) if farm_id else False,
                "question": q_clean,
                "answer": answer,
                "citations_json": json.dumps(citations, ensure_ascii=False),
                "source_type": source_type,
                "answered_from_kb": answered_from_kb,
                "safety_refusal_triggered": safety_refusal,
                "quoted_drug_info_shown": quoted_drug_shown,
            }
        )

        return {
            "query_log_id": log_rec.id,
            "user_role": role,
            "source_type": source_type,
            "answer": answer,
            "citations": citations,
            "answered_from_kb": answered_from_kb,
            "safety_refusal_triggered": safety_refusal,
            "quoted_drug_info_shown": quoted_drug_shown,
        }


class DaftarKbChunk(models.Model):
    _name = "daftar.kb.chunk"
    _description = "Knowledge Base Page Chunk with pgvector Embedding"
    _order = "document_id, page_number, chunk_index"

    document_id = fields.Many2one(
        "daftar.kb.document",
        string="Document / المستند",
        required=True,
        ondelete="cascade",
        index=True,
    )
    farm_id = fields.Many2one(
        "daftar.farm",
        string="Farm / المزرعة",
        related="document_id.farm_id",
        store=True,
        readonly=True,
        index=True,
    )
    scope = fields.Selection(
        related="document_id.scope",
        store=True,
        readonly=True,
        index=True,
    )
    is_vet_approved = fields.Boolean(
        related="document_id.is_vet_approved",
        store=True,
        readonly=True,
    )
    page_number = fields.Integer(string="Page Number / رقم الصفحة", required=True)
    chunk_index = fields.Integer(string="Chunk Index", required=True, default=0)
    content = fields.Text(string="Chunk Text / النص", required=True)
    token_count = fields.Integer(string="Approx. Tokens", default=0)
    embedding_model = fields.Char(
        string="Embedding Model",
        default=lambda self: os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-2"),
    )
    embedding_dim = fields.Integer(
        string="Embedding Dimension",
        default=lambda self: get_configured_embedding_dim(),
    )

    @api.constrains("page_number")
    def _check_page_number(self):
        for rec in self:
            if rec.page_number < 1:
                raise ValidationError(_("page_number must be >= 1 for valid citations."))

    def _auto_init(self):
        """Provision pgvector extension, native vector(N) column, and cosine HNSW index."""
        res = super()._auto_init()
        dim = get_configured_embedding_dim()
        cr = self.env.cr

        cr.execute("CREATE EXTENSION IF NOT EXISTS vector")
        cr.execute(
            """
            SELECT format_type(a.atttypid, a.atttypmod)
            FROM pg_attribute a
            JOIN pg_class c ON a.attrelid = c.oid
            WHERE c.relname = %s
              AND a.attname = 'embedding'
              AND NOT a.attisdropped
            """,
            (self._table,),
        )
        row = cr.fetchone()
        expected_type = f"vector({dim})"

        if not row:
            cr.execute(f"ALTER TABLE {self._table} ADD COLUMN embedding {expected_type}")
            _logger.info("Created pgvector column %s.embedding as %s", self._table, expected_type)
        elif row[0] != expected_type:
            _logger.warning(
                "Column %s.embedding is %s but GEMINI_EMBEDDING_DIM expects %s; "
                "re-embedding is required if you change dimensions.",
                self._table,
                row[0],
                expected_type,
            )

        if dim <= 2000:
            cr.execute(
                f"CREATE INDEX IF NOT EXISTS {self._table}_embedding_hnsw_idx "
                f"ON {self._table} USING hnsw (embedding vector_cosine_ops)"
            )
        return res


class DaftarKbQueryLog(models.Model):
    _name = "daftar.kb.query.log"
    _description = "Knowledge Base Q&A Audit Log (سجل استعلامات قاعدة المعرفة)"
    _order = "create_date desc, id desc"

    user_id = fields.Many2one(
        "res.users",
        string="User / المستخدم",
        default=lambda self: self.env.user,
        required=True,
        readonly=True,
        index=True,
    )
    user_role = fields.Selection(
        [
            ("farmer", "Farmer / مربي"),
            ("vet", "Veterinarian / طبيب بيطري"),
            ("admin", "Admin / مدير"),
        ],
        string="Role / الدور",
        required=True,
        readonly=True,
    )
    farm_id = fields.Many2one("daftar.farm", string="Farm Context / المزرعة", ondelete="set null")
    source_type = fields.Selection(
        [
            ("kb_rag", "Uploaded Documents (RAG)"),
            ("database", "Database Query (Flock Numbers)"),
            ("safety_refusal", "Safety Refusal"),
            ("no_evidence", "No Supporting Document Found"),
        ],
        string="Answer Source / مصدر الإجابة",
        default="kb_rag",
        required=True,
        readonly=True,
    )
    question = fields.Text(string="Question / السؤال", required=True, readonly=True)
    answer = fields.Text(string="Answer / الإجابة", required=True, readonly=True)
    citations_json = fields.Text(string="Citations JSON", readonly=True)
    answered_from_kb = fields.Boolean(string="Answered From KB", default=False, readonly=True)
    safety_refusal_triggered = fields.Boolean(string="Safety Refusal", default=False, readonly=True)
    quoted_drug_info_shown = fields.Boolean(
        string="Approved Drug Citation Shown (Vet Only)",
        default=False,
        readonly=True,
    )
