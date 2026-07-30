# Branded legal document generators -> NDA, DPA, MSA.
# Each function returns a python-docx Document ready for HttpResponse.

from datetime import date

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Cm, Inches, Pt, RGBColor

BRAND = RGBColor(0xE8, 0x74, 0x0C)  # #e8740c
DARK = RGBColor(0x1A, 0x1A, 0x1A)
MID = RGBColor(0x4A, 0x4A, 0x4A)
LIGHT = RGBColor(0x8A, 0x8A, 0x8A)

COMPANY = "DataBrew (Pty) Ltd"
TAGLINE = "Raw data in. Clear insights out."
ADDRESS = "Johannesburg, Gauteng, South Africa"

TODAY = None  # set at call time


def _today():
    return TODAY or date.today()


def _setup_doc():
    """Create a Document with base styles configured."""
    doc = Document()

    # Page margins
    for section in doc.sections:
        section.top_margin = Cm(2.5)
        section.bottom_margin = Cm(2)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(2.5)

    # Default style
    style = doc.styles['Normal']
    font = style.font
    font.name = 'Calibri'
    font.size = Pt(11)
    font.color.rgb = DARK
    pf = style.paragraph_format
    pf.space_after = Pt(6)
    pf.line_spacing = 1.15

    return doc


def _doc_header(doc, title, subtitle=None):
    """Add branded header to the document."""
    # DataBrew wordmark
    p = doc.add_paragraph()
    run = p.add_run("Data")
    run.font.size = Pt(22)
    run.font.bold = True
    run.font.color.rgb = DARK
    run.font.name = 'Calibri'
    run = p.add_run("Brew")
    run.font.size = Pt(22)
    run.font.bold = True
    run.font.color.rgb = BRAND
    run.font.name = 'Calibri'
    p.paragraph_format.space_after = Pt(2)

    # Tagline
    p = doc.add_paragraph()
    run = p.add_run(TAGLINE)
    run.font.size = Pt(9)
    run.font.color.rgb = LIGHT
    run.font.italic = True
    p.paragraph_format.space_after = Pt(18)

    # Divider line
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(18)
    # Add a border-bottom via XML
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:bottom w:val="single" w:sz="6" w:space="1" w:color="E8740C"/>'
        f'</w:pBdr>'
    )
    pPr.append(pBdr)

    # Document title
    p = doc.add_paragraph()
    run = p.add_run(title)
    run.font.size = Pt(24)
    run.font.bold = True
    run.font.color.rgb = DARK
    run.font.name = 'Georgia'
    p.paragraph_format.space_after = Pt(4)

    # Subtitle / version
    sub = subtitle or f"Version 1.0 -> Effective {_today().strftime('%d %B %Y')}"
    p = doc.add_paragraph()
    run = p.add_run(sub)
    run.font.size = Pt(10)
    run.font.color.rgb = LIGHT
    p.paragraph_format.space_after = Pt(24)


def _section_heading(doc, number, title):
    """Add a numbered section heading."""
    p = doc.add_paragraph()
    run = p.add_run(f"{number}.  {title}")
    run.font.size = Pt(14)
    run.font.bold = True
    run.font.color.rgb = BRAND
    run.font.name = 'Georgia'
    p.paragraph_format.space_before = Pt(18)
    p.paragraph_format.space_after = Pt(6)


def _summary_box(doc, text):
    """Add a plain-language summary paragraph with left accent border."""
    p = doc.add_paragraph()
    run = p.add_run("In plain language:  ")
    run.font.bold = True
    run.font.size = Pt(10)
    run.font.color.rgb = BRAND
    run = p.add_run(text)
    run.font.size = Pt(10)
    run.font.italic = True
    run.font.color.rgb = MID
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.left_indent = Cm(0.5)
    # Left border
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:left w:val="single" w:sz="12" w:space="8" w:color="E8740C"/>'
        f'</w:pBdr>'
    )
    pPr.append(pBdr)


def _body(doc, text):
    """Add a body paragraph."""
    p = doc.add_paragraph(text)
    p.paragraph_format.space_after = Pt(6)
    for run in p.runs:
        run.font.size = Pt(11)
        run.font.color.rgb = DARK


def _sub_heading(doc, text):
    """Add a sub-section heading (unnumbered, bold)."""
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(11)
    run.font.bold = True
    run.font.color.rgb = DARK
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(4)


def _bullet(doc, text):
    """Add a bullet point."""
    p = doc.add_paragraph(text, style='List Bullet')
    p.paragraph_format.space_after = Pt(3)
    for run in p.runs:
        run.font.size = Pt(11)
        run.font.color.rgb = DARK


def _signature_block(doc):
    """Add a dual signature block at the end of the document."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(30)
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="6" w:color="E8740C"/>'
        f'</w:pBdr>'
    )
    pPr.append(pBdr)

    # Signature table
    table = doc.add_table(rows=5, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    # Set column widths
    for row in table.rows:
        row.cells[0].width = Inches(3)
        row.cells[1].width = Inches(3)

    headers = [f"For and on behalf of\n{COMPANY}", "For and on behalf of\n[Client Name]"]
    fields = ["Name:", "Title:", "Date:", "Signature:"]

    for col_idx, header in enumerate(headers):
        cell = table.cell(0, col_idx)
        p = cell.paragraphs[0]
        run = p.add_run(header)
        run.font.size = Pt(11)
        run.font.bold = True
        run.font.color.rgb = BRAND
        p.paragraph_format.space_after = Pt(12)

    for row_idx, field in enumerate(fields, start=1):
        for col_idx in range(2):
            cell = table.cell(row_idx, col_idx)
            p = cell.paragraphs[0]
            run = p.add_run(field)
            run.font.size = Pt(10)
            run.font.color.rgb = MID
            run = p.add_run("  " + "_" * 30)
            run.font.size = Pt(10)
            run.font.color.rgb = LIGHT
            p.paragraph_format.space_after = Pt(10)

    # Remove table borders
    tbl = table._tbl
    tblPr = tbl.tblPr if tbl.tblPr is not None else parse_xml(f'<w:tblPr {nsdecls("w")}/>')
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        f'<w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        f'<w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        f'<w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        f'<w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        f'<w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(borders)


def _footer(doc):
    """Add page footer with confidentiality notice."""
    section = doc.sections[0]
    footer = section.footer
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(f"Confidential -> {COMPANY} -> {ADDRESS}")
    run.font.size = Pt(8)
    run.font.color.rgb = LIGHT


# ═══════════════════════════════════════════════════════════════
#  NDA -> Non-Disclosure Agreement
# ═══════════════════════════════════════════════════════════════

def build_nda():
    """Generate a branded Mutual Non-Disclosure Agreement."""
    doc = _setup_doc()
    _doc_header(doc, "Non-Disclosure Agreement", f"Mutual NDA -> Version 1.0 -> {_today().strftime('%d %B %Y')}")
    _footer(doc)

    # ── Parties ──
    _section_heading(doc, 1, "Parties")
    _summary_box(doc, "This agreement is between DataBrew and your company. Both sides agree to keep each other's information confidential.")
    _body(doc, "This Mutual Non-Disclosure Agreement (\"Agreement\") is entered into as of [Effective Date] between:")
    _bullet(doc, f"{COMPANY}, a company registered in the Republic of South Africa, with its principal place of business at {ADDRESS} (\"DataBrew\"); and")
    _bullet(doc, "[Client Name], a company registered in [Country], with its principal place of business at [Client Address] (the \"Client\").")
    _body(doc, "DataBrew and the Client are collectively referred to as the \"Parties\" and individually as a \"Party\".")

    # ── Definitions ──
    _section_heading(doc, 2, "Definitions")
    _summary_box(doc, "Here we define what counts as confidential information -> essentially, any business or technical information shared between us.")
    _body(doc, "\"Confidential Information\" means any and all non-public information disclosed by one Party (the \"Disclosing Party\") to the other Party (the \"Receiving Party\"), whether orally, in writing, electronically, or by any other means, including but not limited to:")
    _bullet(doc, "Business information: client lists, pricing, financial data, business plans, strategies, and marketing materials;")
    _bullet(doc, "Technical information: software, algorithms, data models, system architecture, source code, APIs, and databases;")
    _bullet(doc, "Data: any raw data, processed data, analytics, reports, or insights derived from data processing activities;")
    _bullet(doc, "Commercial terms: the terms, pricing, and scope of the engagement between the Parties.")

    # ── Obligations ──
    _section_heading(doc, 3, "Obligations of the Receiving Party")
    _summary_box(doc, "If we share confidential information with each other, we both promise to protect it with the same care we'd use for our own secrets.")
    _body(doc, "The Receiving Party agrees to:")
    _bullet(doc, "Hold all Confidential Information in strict confidence;")
    _bullet(doc, "Not disclose Confidential Information to any third party without prior written consent of the Disclosing Party;")
    _bullet(doc, "Use Confidential Information solely for the purpose of evaluating or performing the business relationship between the Parties;")
    _bullet(doc, "Protect Confidential Information using at least the same degree of care it uses to protect its own confidential information, but in no event less than a reasonable standard of care;")
    _bullet(doc, "Restrict access to Confidential Information to employees, agents, and contractors who have a genuine need to know and who are bound by confidentiality obligations no less restrictive than those contained in this Agreement.")

    # ── Permitted Disclosures ──
    _section_heading(doc, 4, "Permitted Disclosures")
    _summary_box(doc, "There are limited situations where disclosure is allowed -> like when the law requires it, or to your team members who need the information to do their jobs.")
    _body(doc, "The Receiving Party may disclose Confidential Information:")
    _bullet(doc, "To its employees, directors, officers, and professional advisers who need access to perform their duties, provided they are bound by equivalent confidentiality obligations;")
    _bullet(doc, "Where required by law, regulation, or court order, provided the Receiving Party gives prompt written notice to the Disclosing Party (where legally permitted) and cooperates to limit the scope of disclosure.")

    # ── Exclusions ──
    _section_heading(doc, 5, "Exclusions")
    _summary_box(doc, "Some information doesn't count as confidential -> for example, if it's already public knowledge or you already knew it before we told you.")
    _body(doc, "Confidential Information does not include information that:")
    _bullet(doc, "Is or becomes publicly available through no fault of the Receiving Party;")
    _bullet(doc, "Was already known to the Receiving Party prior to disclosure, as evidenced by written records;")
    _bullet(doc, "Is independently developed by the Receiving Party without use of the Confidential Information;")
    _bullet(doc, "Is rightfully received from a third party without restriction on disclosure.")

    # ── Term ──
    _section_heading(doc, 6, "Term and Duration")
    _summary_box(doc, "This agreement starts when both parties sign it and continues for the duration of our business relationship, plus two years after it ends.")
    _body(doc, "This Agreement shall become effective on the date of execution by both Parties and shall continue for the duration of the business relationship between the Parties.")
    _body(doc, "The obligations of confidentiality set out in this Agreement shall survive the termination of this Agreement and shall remain in full force and effect for a period of two (2) years following the date of termination or expiry of the business relationship, whichever is later.")

    # ── Return of Information ──
    _section_heading(doc, 7, "Return and Destruction of Information")
    _summary_box(doc, "When our business relationship ends, we'll each return or destroy the other's confidential information and confirm we've done so.")
    _body(doc, "Upon termination of this Agreement or upon written request by the Disclosing Party, the Receiving Party shall promptly:")
    _bullet(doc, "Return all tangible materials containing Confidential Information;")
    _bullet(doc, "Permanently delete or destroy all electronic copies of Confidential Information in its possession or control;")
    _bullet(doc, "Provide written certification of such return or destruction within fourteen (14) days of the request.")
    _body(doc, "The Receiving Party may retain one (1) archival copy of Confidential Information solely for compliance and legal record-keeping purposes, subject to the ongoing confidentiality obligations of this Agreement.")

    # ── Remedies ──
    _section_heading(doc, 8, "Remedies")
    _summary_box(doc, "If either of us breaks this agreement, the other party can seek urgent legal relief because money alone might not fix the damage.")
    _body(doc, "The Parties acknowledge that a breach of this Agreement may cause irreparable harm for which monetary damages would be an inadequate remedy. Accordingly, the Disclosing Party shall be entitled to seek injunctive or other equitable relief in addition to any other remedies available at law, without the requirement of posting a bond.")

    # ── Governing Law ──
    _section_heading(doc, 9, "Governing Law and Jurisdiction")
    _summary_box(doc, "South African law applies, and any disputes will be handled in the Gauteng Division of the High Court.")
    _body(doc, "This Agreement shall be governed by and construed in accordance with the laws of the Republic of South Africa.")
    _body(doc, "The Parties submit to the exclusive jurisdiction of the Gauteng Division of the High Court of South Africa for any disputes arising out of or in connection with this Agreement.")

    # ── General ──
    _section_heading(doc, 10, "General Provisions")
    _summary_box(doc, "Standard legal housekeeping -> this is the complete agreement, changes must be in writing, and neither party can transfer their obligations without consent.")
    _bullet(doc, "Entire Agreement: This Agreement constitutes the entire agreement between the Parties with respect to its subject matter and supersedes all prior agreements, understandings, and negotiations.")
    _bullet(doc, "Amendments: No amendment or modification shall be effective unless made in writing and signed by both Parties.")
    _bullet(doc, "Waiver: No failure or delay in exercising any right under this Agreement shall operate as a waiver thereof.")
    _bullet(doc, "Severability: If any provision of this Agreement is found to be invalid or unenforceable, the remaining provisions shall continue in full force and effect.")
    _bullet(doc, "Assignment: Neither Party may assign or transfer this Agreement without the prior written consent of the other Party.")
    _bullet(doc, "Counterparts: This Agreement may be executed in counterparts, each of which shall be deemed an original.")

    _signature_block(doc)
    return doc


# ═══════════════════════════════════════════════════════════════
#  DPA -> Data Processing Agreement (POPIA)
# ═══════════════════════════════════════════════════════════════

def build_dpa():
    """Generate a branded POPIA-compliant Data Processing Agreement."""
    doc = _setup_doc()
    _doc_header(doc, "Data Processing Agreement", f"POPIA Compliant -> Version 1.0 -> {_today().strftime('%d %B %Y')}")
    _footer(doc)

    # ── Parties ──
    _section_heading(doc, 1, "Parties and Background")
    _summary_box(doc, "This agreement governs how DataBrew handles your data. You're the data owner (Responsible Party) and we're the processor (Operator) under South African data protection law.")
    _body(doc, "This Data Processing Agreement (\"DPA\") is entered into as of [Effective Date] between:")
    _bullet(doc, f"{COMPANY} (\"DataBrew\" / \"Operator\"), acting as Operator as defined in the Protection of Personal Information Act 4 of 2013 (\"POPIA\"); and")
    _bullet(doc, "[Client Name] (the \"Client\" / \"Responsible Party\"), acting as Responsible Party as defined in POPIA.")
    _body(doc, "This DPA forms part of and is supplementary to the Master Service Agreement between the Parties. In the event of any conflict between this DPA and the MSA, this DPA shall take precedence in respect of data processing matters.")

    # ── Definitions ──
    _section_heading(doc, 2, "Definitions")
    _summary_box(doc, "We use the same definitions as POPIA -> South Africa's data protection law. Here are the key terms.")
    _bullet(doc, "\"Personal Information\" has the meaning ascribed to it in Section 1 of POPIA and includes any information relating to an identifiable, living, natural person or an identifiable, existing juristic person.")
    _bullet(doc, "\"Processing\" has the meaning ascribed to it in Section 1 of POPIA and includes any operation or activity concerning personal information, including collection, receipt, recording, organisation, storage, updating, retrieval, consultation, use, dissemination, or destruction.")
    _bullet(doc, "\"Responsible Party\" means the Client, being the party that determines the purpose of and means for processing personal information (per POPIA Section 1).")
    _bullet(doc, "\"Operator\" means DataBrew, being the party that processes personal information on behalf of the Responsible Party (per POPIA Section 1).")
    _bullet(doc, "\"Data Subject\" means the person to whom personal information relates (per POPIA Section 1).")
    _bullet(doc, "\"Information Regulator\" means the Information Regulator established under Section 39 of POPIA.")
    _bullet(doc, "\"Security Compromise\" means any breach of security leading to the accidental or unlawful destruction, loss, alteration, unauthorised disclosure of, or access to, personal information.")

    # ── Scope ──
    _section_heading(doc, 3, "Scope of Processing")
    _summary_box(doc, "We process your sales and operational data to provide analytics. Here's exactly what data we handle and why.")
    _body(doc, "DataBrew processes Client data solely for the purpose of providing data analytics services as described in the Master Service Agreement. The processing activities include:")
    _sub_heading(doc, "Types of data processed:")
    _bullet(doc, "Point-of-sale and transaction data (dates, amounts, quantities, product names)")
    _bullet(doc, "Location and branch identifiers")
    _bullet(doc, "Product and category information")
    _bullet(doc, "Where provided: cost prices, supplier references, barcodes")
    _bullet(doc, "User account information for platform access (name, email, role)")
    _sub_heading(doc, "Processing activities:")
    _bullet(doc, "Ingestion, cleaning, and standardisation of raw data files")
    _bullet(doc, "Mapping and categorisation of products and locations")
    _bullet(doc, "Aggregation and analysis to produce dashboards, reports, and insights")
    _bullet(doc, "Storage of processed data for historical trend analysis")
    _body(doc, "DataBrew shall not process personal information for any purpose other than those set out in this DPA and the MSA, unless required to do so by law.")

    # ── DataBrew Obligations ──
    _section_heading(doc, 4, "DataBrew's Obligations as Operator")
    _summary_box(doc, "We follow your instructions on how to handle data, keep it secure, and tell you promptly if anything goes wrong.")
    _body(doc, "In accordance with Section 21 of POPIA, DataBrew as Operator shall:")
    _bullet(doc, "Process personal information only on the documented instructions of the Client, unless required to process by law applicable to DataBrew;")
    _bullet(doc, "Ensure that persons authorised to process personal information have committed themselves to confidentiality or are under an appropriate statutory obligation of confidentiality;")
    _bullet(doc, "Implement and maintain appropriate technical and organisational security measures as set out in Section 5 of this DPA;")
    _bullet(doc, "Not engage another processor (sub-processor) without the prior written consent of the Client, subject to Section 6 of this DPA;")
    _bullet(doc, "Assist the Client in responding to requests from Data Subjects exercising their rights under POPIA;")
    _bullet(doc, "Assist the Client in ensuring compliance with the obligations under Sections 19 to 22 of POPIA (security, notification of security compromises);")
    _bullet(doc, "At the choice of the Client, delete or return all personal information after the end of the provision of services, and delete existing copies unless storage is required by law;")
    _bullet(doc, "Make available to the Client all information necessary to demonstrate compliance with this DPA and allow for and contribute to audits.")

    # ── Security ──
    _section_heading(doc, 5, "Security Measures")
    _summary_box(doc, "We take data security seriously. Here's what we do to keep your data safe -> from encryption to access controls to regular monitoring.")
    _body(doc, "In accordance with Section 19 of POPIA, DataBrew implements and maintains the following security measures:")
    _sub_heading(doc, "Technical measures:")
    _bullet(doc, "Encryption of data in transit (TLS 1.2+) and at rest (AES-256)")
    _bullet(doc, "Role-based access controls with the principle of least privilege")
    _bullet(doc, "Multi-factor authentication for administrative access")
    _bullet(doc, "Automated audit logging of all data access and modifications")
    _bullet(doc, "Regular security patching and vulnerability assessments")
    _bullet(doc, "Automated backups with encryption and geographic redundancy")
    _sub_heading(doc, "Organisational measures:")
    _bullet(doc, "Confidentiality agreements with all employees and contractors")
    _bullet(doc, "Data protection training for all personnel with access to personal information")
    _bullet(doc, "Documented incident response and breach notification procedures")
    _bullet(doc, "Periodic review and testing of security measures")

    # ── Sub-processing ──
    _section_heading(doc, 6, "Sub-processing")
    _summary_box(doc, "We use trusted hosting providers to run our platform. We'll tell you who they are and make sure they follow the same rules.")
    _body(doc, "DataBrew uses the following categories of sub-processors for the provision of its services:")
    _bullet(doc, "Cloud hosting providers (for application and database hosting)")
    _bullet(doc, "Content delivery and security services")
    _body(doc, "DataBrew shall provide the Client with a current list of sub-processors upon request. DataBrew shall notify the Client in writing of any intended addition or replacement of sub-processors, giving the Client the opportunity to object to such changes within fourteen (14) days.")
    _body(doc, "DataBrew shall ensure that all sub-processors are bound by written agreements that impose data protection obligations no less onerous than those set out in this DPA.")

    # ── Data Subject Rights ──
    _section_heading(doc, 7, "Data Subject Rights")
    _summary_box(doc, "If someone asks to see, correct, or delete their data, we'll help you handle that request promptly.")
    _body(doc, "DataBrew shall assist the Client in fulfilling its obligations to respond to Data Subject requests under POPIA, including:")
    _bullet(doc, "Right of access (Section 23): providing confirmation of whether personal information is held and access to such information;")
    _bullet(doc, "Right to correction (Section 24): correcting or deleting personal information that is inaccurate, irrelevant, excessive, out of date, or misleading;")
    _bullet(doc, "Right to object (Section 11(3)): ceasing to process personal information where a Data Subject objects on reasonable grounds;")
    _bullet(doc, "Right to deletion (Section 24): destroying or deleting personal information that is no longer required.")
    _body(doc, "DataBrew shall respond to Client instructions regarding Data Subject requests within five (5) business days.")

    # ── Breach Notification ──
    _section_heading(doc, 8, "Security Compromise Notification")
    _summary_box(doc, "If there's ever a data breach, we'll notify you within 72 hours and work with you to report it to the Information Regulator as required by POPIA.")
    _body(doc, "In accordance with Section 22 of POPIA, in the event of a Security Compromise, DataBrew shall:")
    _bullet(doc, "Notify the Client without undue delay and in any event within seventy-two (72) hours of becoming aware of the Security Compromise;")
    _bullet(doc, "Provide sufficient detail to enable the Client to fulfil its own notification obligations to the Information Regulator and affected Data Subjects under Section 22 of POPIA;")
    _bullet(doc, "Cooperate with the Client and take reasonable commercial steps to assist in the investigation, mitigation, and remediation of the Security Compromise;")
    _bullet(doc, "Document all Security Compromises, including the facts, effects, and remedial action taken.")
    _body(doc, "The notification to the Client shall include, to the extent known: the nature of the compromise, categories and approximate number of Data Subjects affected, likely consequences, and measures taken or proposed to address the compromise.")

    # ── Cross-Border ──
    _section_heading(doc, 9, "Cross-Border Transfers")
    _summary_box(doc, "Your data stays in South Africa unless you explicitly agree otherwise. This protects you under POPIA's rules about international data transfers.")
    _body(doc, "In accordance with Section 72 of POPIA, DataBrew shall not transfer personal information to a recipient in a foreign country unless:")
    _bullet(doc, "The recipient is subject to a law, binding corporate rules, or binding agreement which provide an adequate level of protection substantially similar to POPIA;")
    _bullet(doc, "The Data Subject has consented to the transfer;")
    _bullet(doc, "The transfer is necessary for the performance of the agreement between the Client and DataBrew; or")
    _bullet(doc, "The transfer is for the benefit of the Data Subject and it is not reasonably practicable to obtain their consent.")
    _body(doc, "DataBrew's primary data processing and storage infrastructure is located within the Republic of South Africa. Any change to this arrangement shall require prior written consent of the Client.")

    # ── Retention ──
    _section_heading(doc, 10, "Retention and Deletion")
    _summary_box(doc, "We only keep your data for as long as we're providing services to you. After our agreement ends, we delete everything within 30 days (unless you ask for an export first).")
    _body(doc, "DataBrew shall retain Client personal information only for as long as necessary to provide the services under the MSA and for any additional period required by applicable law.")
    _body(doc, "Upon termination or expiry of the MSA:")
    _bullet(doc, "DataBrew shall provide the Client with thirty (30) days to request an export of their data in a standard machine-readable format;")
    _bullet(doc, "Following the export period (or if no export is requested), DataBrew shall securely delete or destroy all personal information within thirty (30) days;")
    _bullet(doc, "DataBrew shall provide written confirmation of deletion upon request.")

    # ── Audit ──
    _section_heading(doc, 11, "Audit Rights")
    _summary_box(doc, "You have the right to check that we're doing what we promised with your data. We'll cooperate fully with any reasonable audit.")
    _body(doc, "The Client (or an independent auditor appointed by the Client) may, upon thirty (30) days' written notice, conduct an audit of DataBrew's data processing activities and security measures to verify compliance with this DPA.")
    _body(doc, "DataBrew shall cooperate with such audits and make available all information, systems, and personnel reasonably necessary. Audits shall be conducted during normal business hours and shall not unreasonably interfere with DataBrew's operations.")
    _body(doc, "The costs of any audit shall be borne by the Client, unless the audit reveals a material breach of this DPA by DataBrew, in which case the costs shall be borne by DataBrew.")

    # ── Governing Law ──
    _section_heading(doc, 12, "Governing Law")
    _summary_box(doc, "This agreement is governed by South African law, specifically POPIA (the Protection of Personal Information Act).")
    _body(doc, "This DPA shall be governed by the Protection of Personal Information Act 4 of 2013 (POPIA) and the laws of the Republic of South Africa.")
    _body(doc, "The Parties submit to the exclusive jurisdiction of the Gauteng Division of the High Court of South Africa for any disputes arising out of or in connection with this DPA.")

    _signature_block(doc)
    return doc


# ═══════════════════════════════════════════════════════════════
#  MSA -> Master Service Agreement
# ═══════════════════════════════════════════════════════════════

def build_msa():
    """Generate a branded Master Service Agreement."""
    doc = _setup_doc()
    _doc_header(doc, "Master Service Agreement", f"Version 1.0 -> {_today().strftime('%d %B %Y')}")
    _footer(doc)

    # ── Parties ──
    _section_heading(doc, 1, "Parties")
    _summary_box(doc, "This is the main contract between DataBrew and your company, covering everything about our service -> what we do, what it costs, and what happens if something goes wrong.")
    _body(doc, "This Master Service Agreement (\"MSA\" or \"Agreement\") is entered into as of [Effective Date] between:")
    _bullet(doc, f"{COMPANY}, a company registered in the Republic of South Africa, with its principal place of business at {ADDRESS} (\"DataBrew\"); and")
    _bullet(doc, "[Client Name], a company registered in [Country], with its principal place of business at [Client Address] (the \"Client\").")

    # ── Definitions ──
    _section_heading(doc, 2, "Definitions and Interpretation")
    _summary_box(doc, "The key terms used throughout this agreement and what they mean.")
    _bullet(doc, "\"Services\" means the data analytics services provided by DataBrew as described in Section 3 of this Agreement.")
    _bullet(doc, "\"Platform\" means the DataBrew web-based analytics platform, including all dashboards, reports, and tools made available to the Client.")
    _bullet(doc, "\"Client Data\" means all data uploaded, transmitted, or otherwise provided by the Client to DataBrew for processing.")
    _bullet(doc, "\"Deliverables\" means the dashboards, reports, insights, and any other outputs produced by DataBrew from Client Data.")
    _bullet(doc, "\"Authorised Users\" means the Client's employees and contractors who are granted access to the Platform.")
    _bullet(doc, "\"Subscription Tier\" means the service level selected by the Client (Starter, Professional, or Enterprise).")

    # ── Services ──
    _section_heading(doc, 3, "Services")
    _summary_box(doc, "Here's what DataBrew does for you -> we take your raw data, clean it up, and give you dashboards and insights you can act on.")
    _body(doc, "DataBrew shall provide the following services to the Client:")
    _bullet(doc, "Data ingestion: automated collection and import of Client Data from agreed data sources (POS systems, spreadsheets, or direct uploads);")
    _bullet(doc, "Data processing: cleaning, standardisation, mapping, and categorisation of raw data into a structured analytics-ready format;")
    _bullet(doc, "Analytics and reporting: production and maintenance of interactive dashboards covering sales performance, product analysis, location comparisons, and trend insights;")
    _bullet(doc, "Platform access: provision of secure, web-based access to the DataBrew Platform for Authorised Users;")
    _bullet(doc, "Support: email and platform-based support during business hours (Monday to Friday, 08:00-17:00 SAST, excluding South African public holidays).")

    # ── Client Obligations ──
    _section_heading(doc, 4, "Client Obligations")
    _summary_box(doc, "For us to do our job well, we need a few things from you -> mainly accurate data delivered on time.")
    _body(doc, "The Client agrees to:")
    _bullet(doc, "Provide complete and accurate data files in the agreed format and frequency;")
    _bullet(doc, "Designate at least one primary contact person for communication with DataBrew;")
    _bullet(doc, "Ensure that Authorised Users comply with the Platform's acceptable use policies;")
    _bullet(doc, "Promptly notify DataBrew of any changes to data sources, formats, or business structure that may affect the Services;")
    _bullet(doc, "Ensure that it has obtained all necessary consents and authorisations to share Client Data with DataBrew for processing.")

    # ── Fees ──
    _section_heading(doc, 5, "Fees and Payment")
    _summary_box(doc, "What the service costs, when invoices go out, and when they're due. All prices are in South African Rand plus VAT.")
    _body(doc, "The Client shall pay DataBrew the following fees:")
    _sub_heading(doc, "Subscription fees:")
    _bullet(doc, "Starter Tier: R3,500 per month (or as per the accepted quotation)")
    _bullet(doc, "Professional Tier: As per quotation")
    _bullet(doc, "Enterprise Tier: As per quotation")
    _body(doc, "Selected tier: [Subscription Tier] at R[Monthly Fee] per month (excl. VAT).")
    _sub_heading(doc, "Payment terms:")
    _bullet(doc, "Invoices shall be issued monthly in arrears on the first business day of each month;")
    _bullet(doc, "Payment is due within thirty (30) days of the invoice date;")
    _bullet(doc, "All fees are quoted in South African Rand (ZAR) and are exclusive of Value Added Tax (VAT) at the prevailing rate (currently 15%);")
    _bullet(doc, "Late payments shall attract interest at the rate of 2% per month on the outstanding balance;")
    _bullet(doc, "DataBrew reserves the right to suspend access to the Platform if any invoice remains unpaid for more than sixty (60) days.")

    # ── IP ──
    _section_heading(doc, 6, "Intellectual Property")
    _summary_box(doc, "You own your data. We own our platform and methods. You get a licence to use the dashboards, and we can use anonymised, aggregated data to improve our service.")
    _bullet(doc, "Client Data: The Client retains all rights, title, and interest in and to Client Data. Nothing in this Agreement transfers ownership of Client Data to DataBrew.")
    _bullet(doc, "Platform and methodology: DataBrew retains all rights, title, and interest in the Platform, including its software, algorithms, data models, processes, and know-how.")
    _bullet(doc, "Licence grant: DataBrew grants the Client a non-exclusive, non-transferable licence to access and use the Platform and Deliverables for the Client's internal business purposes during the term of this Agreement.")
    _bullet(doc, "Aggregated data: DataBrew may use anonymised, aggregated data (from which the Client cannot be identified) for the purpose of improving its services, benchmarking, and research. No individually identifiable Client Data will be shared with third parties.")

    # ── SLA ──
    _section_heading(doc, 7, "Service Levels")
    _summary_box(doc, "We aim for 99.5% platform uptime and will process your data within agreed timeframes.")
    _bullet(doc, "Platform availability: DataBrew shall use commercially reasonable efforts to maintain Platform availability of 99.5% per calendar month, measured excluding scheduled maintenance windows;")
    _bullet(doc, "Scheduled maintenance: DataBrew shall provide at least 24 hours' notice of planned maintenance and shall schedule such maintenance outside of business hours where practicable;")
    _bullet(doc, "Data processing: Uploaded data files shall be processed and available on the Platform within 24 hours for daily-frequency clients, or within 48 hours for weekly/monthly-frequency clients;")
    _bullet(doc, "Support response: DataBrew shall acknowledge support requests within 4 business hours and provide a substantive response or resolution within 2 business days.")

    # ── Warranties ──
    _section_heading(doc, 8, "Warranties")
    _summary_box(doc, "We promise to do a professional job and keep the platform secure. You promise that the data you give us is yours to share.")
    _sub_heading(doc, "DataBrew warrants that:")
    _bullet(doc, "It shall perform the Services with reasonable skill and care, consistent with generally accepted industry standards;")
    _bullet(doc, "The Platform shall be free from viruses, malware, and other harmful code;")
    _bullet(doc, "It shall comply with all applicable laws and regulations, including POPIA.")
    _sub_heading(doc, "The Client warrants that:")
    _bullet(doc, "It has the authority to enter into this Agreement and to provide Client Data to DataBrew;")
    _bullet(doc, "Client Data does not infringe the rights of any third party;")
    _bullet(doc, "It has obtained all necessary consents for the processing of personal information contained in Client Data.")

    # ── Limitation of Liability ──
    _section_heading(doc, 9, "Limitation of Liability")
    _summary_box(doc, "Our liability is capped at 12 months' worth of fees. We're not liable for indirect losses like lost profits -> this is standard for B2B service agreements.")
    _body(doc, "To the maximum extent permitted by law:")
    _bullet(doc, "DataBrew's total aggregate liability under or in connection with this Agreement shall not exceed the total fees paid by the Client to DataBrew in the twelve (12) months immediately preceding the event giving rise to the claim;")
    _bullet(doc, "Neither Party shall be liable to the other for any indirect, incidental, special, consequential, or punitive damages, including but not limited to loss of profits, loss of business, loss of data, or loss of goodwill, regardless of whether such damages were foreseeable;")
    _bullet(doc, "Nothing in this Agreement shall exclude or limit liability for fraud, wilful misconduct, death or personal injury caused by negligence, or any other liability that cannot be excluded by law.")

    # ── Indemnification ──
    _section_heading(doc, 10, "Indemnification")
    _summary_box(doc, "If either party causes a problem for the other by breaking this agreement, they agree to cover the costs.")
    _body(doc, "Each Party (the \"Indemnifying Party\") shall indemnify, defend, and hold harmless the other Party (the \"Indemnified Party\") from and against any claims, damages, losses, and expenses (including reasonable legal fees) arising out of or relating to:")
    _bullet(doc, "A material breach of this Agreement by the Indemnifying Party;")
    _bullet(doc, "Any negligent or wrongful act or omission of the Indemnifying Party;")
    _bullet(doc, "Any breach of applicable data protection laws by the Indemnifying Party.")

    # ── Term and Termination ──
    _section_heading(doc, 11, "Term and Termination")
    _summary_box(doc, "The contract runs for 12 months and renews automatically. Either party can end it with written notice -> 30 days if there's a problem, 90 days if you just want to stop.")
    _sub_heading(doc, "Initial term:")
    _body(doc, "This Agreement shall commence on [Effective Date] and continue for an initial period of twelve (12) months (the \"Initial Term\").")
    _sub_heading(doc, "Renewal:")
    _body(doc, "Following the Initial Term, this Agreement shall automatically renew for successive periods of twelve (12) months (each a \"Renewal Term\") unless either Party provides written notice of non-renewal at least sixty (60) days before the end of the then-current term.")
    _sub_heading(doc, "Termination for cause:")
    _body(doc, "Either Party may terminate this Agreement with thirty (30) days' written notice if the other Party materially breaches this Agreement and fails to cure such breach within the notice period.")
    _sub_heading(doc, "Termination for convenience:")
    _body(doc, "Either Party may terminate this Agreement for any reason by providing ninety (90) days' written notice to the other Party.")

    # ── Effects of Termination ──
    _section_heading(doc, 12, "Effects of Termination")
    _summary_box(doc, "When the contract ends, we'll give you 30 days to download your data, then we'll delete it from our systems.")
    _body(doc, "Upon termination or expiry of this Agreement:")
    _bullet(doc, "DataBrew shall provide the Client with a data export in a standard machine-readable format (CSV or Excel) within thirty (30) days of termination;")
    _bullet(doc, "The Client's access to the Platform shall be suspended on the effective date of termination;")
    _bullet(doc, "DataBrew shall securely delete all Client Data within thirty (30) days following the data export period, in accordance with the Data Processing Agreement;")
    _bullet(doc, "All fees accrued up to the date of termination shall remain payable;")
    _bullet(doc, "Provisions that by their nature should survive termination (including confidentiality, limitation of liability, and indemnification) shall continue in full force and effect.")

    # ── Force Majeure ──
    _section_heading(doc, 13, "Force Majeure")
    _summary_box(doc, "Neither party is liable for delays caused by events beyond their control -> including natural disasters, government actions, and (relevant to South Africa) load-shedding.")
    _body(doc, "Neither Party shall be liable for any failure or delay in performing its obligations under this Agreement to the extent that such failure or delay is caused by a Force Majeure Event.")
    _body(doc, "\"Force Majeure Event\" means any event beyond the reasonable control of the affected Party, including but not limited to:")
    _bullet(doc, "Natural disasters, epidemics, or pandemics;")
    _bullet(doc, "War, terrorism, civil unrest, or government sanctions;")
    _bullet(doc, "Power outages, load-shedding, or interruptions to the national electricity supply;")
    _bullet(doc, "Failure of telecommunications or internet infrastructure;")
    _bullet(doc, "Government orders, regulations, or restrictions.")
    _body(doc, "The affected Party shall notify the other Party promptly of the Force Majeure Event and shall use reasonable efforts to mitigate its impact. If a Force Majeure Event continues for more than sixty (60) days, either Party may terminate this Agreement upon written notice.")

    # ── Dispute Resolution ──
    _section_heading(doc, 14, "Dispute Resolution")
    _summary_box(doc, "If we disagree about something, we'll try to sort it out between ourselves first. If that doesn't work, we'll go to mediation, then arbitration, then court -> in that order.")
    _body(doc, "The Parties agree to resolve any disputes arising out of or in connection with this Agreement in the following manner:")
    _bullet(doc, "Negotiation: The Parties shall first attempt to resolve the dispute through good-faith negotiation between senior representatives within fourteen (14) days;")
    _bullet(doc, "Mediation: If negotiation fails, the Parties shall submit the dispute to mediation in Johannesburg, South Africa;")
    _bullet(doc, "Arbitration: If mediation fails within thirty (30) days, the dispute shall be submitted to arbitration in accordance with the Arbitration Act 42 of 1965, conducted in Johannesburg;")
    _bullet(doc, "Litigation: Either Party may approach the Gauteng Division of the High Court of South Africa for urgent interim relief.")

    # ── Governing Law ──
    _section_heading(doc, 15, "Governing Law")
    _summary_box(doc, "South African law applies to this agreement.")
    _body(doc, "This Agreement shall be governed by and construed in accordance with the laws of the Republic of South Africa. The Parties submit to the exclusive jurisdiction of the Gauteng Division of the High Court of South Africa.")

    # ── General ──
    _section_heading(doc, 16, "General Provisions")
    _summary_box(doc, "Standard legal housekeeping to make sure the agreement is complete and enforceable.")
    _bullet(doc, "Entire Agreement: This Agreement, together with the NDA and DPA, constitutes the entire agreement between the Parties and supersedes all prior agreements, understandings, and negotiations.")
    _bullet(doc, "Amendments: No amendment or modification shall be effective unless made in writing and signed by both Parties.")
    _bullet(doc, "Notices: All notices shall be in writing and delivered by email or registered post to the addresses specified above. Notices shall be deemed received on the date of email delivery (with read receipt) or three (3) business days after posting.")
    _bullet(doc, "Waiver: No failure or delay in exercising any right under this Agreement shall operate as a waiver thereof.")
    _bullet(doc, "Severability: If any provision of this Agreement is found to be invalid or unenforceable, the remaining provisions shall continue in full force and effect.")
    _bullet(doc, "Assignment: Neither Party may assign or transfer this Agreement without the prior written consent of the other Party.")
    _bullet(doc, "Counterparts: This Agreement may be executed in counterparts, each of which shall be deemed an original.")
    _bullet(doc, "Relationship: Nothing in this Agreement shall be construed as creating a partnership, joint venture, or employment relationship between the Parties. DataBrew is an independent contractor.")

    _signature_block(doc)
    return doc
