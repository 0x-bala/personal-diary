"""Export one or more diary entries to a clean, formatted PDF."""

from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtGui import QPageLayout, QPageSize, QTextDocument
from PySide6.QtPrintSupport import QPrinter

from src.models import DiaryEntry


def build_entries_html(entries: list[DiaryEntry]) -> str:
    """Build printable HTML representing one or more diary entries."""
    sections: list[str] = []
    for entry in entries:
        title = html.escape(entry.title.strip() or "Untitled Entry")
        date_str = html.escape(entry.entry_date)
        time_str = html.escape(entry.entry_time)
        mood = html.escape(entry.mood)
        tags = ", ".join(f"#{html.escape(t)}" for t in entry.tags) or "None"
        created = html.escape(entry.created_at)
        modified = html.escape(entry.updated_at)
        body = entry.content_html.strip() or f"<p>{html.escape(entry.content_text)}</p>"

        sections.append(
            f"""
            <div style="margin-bottom: 24px; padding-bottom: 16px; border-bottom: 1px solid #CBD5E1;">
                <h2 style="margin: 0 0 6px 0; color: #0F172A;">{title}</h2>
                <p style="margin: 0 0 8px 0; font-size: 10pt; color: #475569;">
                    <strong>Date:</strong> {date_str} &nbsp;|&nbsp;
                    <strong>Time:</strong> {time_str} &nbsp;|&nbsp;
                    <strong>Mood:</strong> {mood} &nbsp;|&nbsp;
                    <strong>Tags:</strong> {tags}
                </p>
                <div style="font-size: 11pt; line-height: 1.5; color: #1E293B;">
                    {body}
                </div>
                <p style="margin-top: 10px; font-size: 8.5pt; color: #64748B;">
                    Created: {created} &nbsp;&bull;&nbsp; Last Modified: {modified}
                </p>
            </div>
            """
        )

    joined = "\n".join(sections)
    return f"""
    <html>
      <head><meta charset="utf-8"></head>
      <body style="font-family: 'Segoe UI', Arial, sans-serif; margin: 20px;">
        <h1 style="color: #1D4ED8; border-bottom: 2px solid #2563EB; padding-bottom: 8px;">
            Personal Diary Export
        </h1>
        {joined}
      </body>
    </html>
    """


def export_entries_to_pdf(entries: list[DiaryEntry], output_path: Path | str) -> Path:
    """Render diary entries to a PDF file using Qt's QPrinter."""
    target = Path(output_path)
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(target))
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageOrientation(QPageLayout.Orientation.Portrait)

    doc = QTextDocument()
    doc.setHtml(build_entries_html(entries))
    doc.print_(printer)
    return target
