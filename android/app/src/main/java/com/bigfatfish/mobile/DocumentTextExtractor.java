package com.bigfatfish.mobile;

import android.content.Context;
import android.net.Uri;

import com.tom_roush.pdfbox.android.PDFBoxResourceLoader;
import com.tom_roush.pdfbox.pdmodel.PDDocument;
import com.tom_roush.pdfbox.text.PDFTextStripper;

import org.xmlpull.v1.XmlPullParser;
import org.xmlpull.v1.XmlPullParserFactory;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.CharsetDecoder;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/** Extracts readable text from the document formats offered by the chat picker. */
final class DocumentTextExtractor {
    private static final int MAX_TEXT_BYTES = 1024 * 1024;
    private static final int MAX_ZIP_ENTRY_BYTES = 12 * 1024 * 1024;
    // PC study.py limits (2026-12 round27 parity): PDF 8 pages, DOCX 1200
    // paragraphs, XLSX first 2 sheets / 80 rows per sheet, PPTX 15 slides.
    private static final int MAX_PDF_PAGES = 8;
    private static final int MAX_XLSX_SHEETS = 2;
    private static final int MAX_XLSX_ROWS = 80;
    private static final int MAX_PPTX_SLIDES = 15;
    private static final int MAX_DOCX_PARAGRAPHS = 1200;
    private static final long MAX_LEGACY_OFFICE_BYTES = 100L * 1024L * 1024L;
    private static final Pattern SHEET_PATTERN = Pattern.compile("xl/worksheets/sheet(\\d+)\\.xml");
    private static final Pattern SLIDE_PATTERN = Pattern.compile("ppt/slides/slide(\\d+)\\.xml");
    private static final Pattern XLSX_PATTERN =
            Pattern.compile("xl/(sharedStrings\\.xml|worksheets/sheet\\d+\\.xml)");
    private static volatile boolean pdfBoxReady;

    static final class Result {
        String kind = "";
        String text = "";
        boolean truncated;
        String error = "";
    }

    private DocumentTextExtractor() {
    }

    static Result extract(Context context, Uri uri, String name, String mime, int charLimit) {
        Result result = new Result();
        String extension = extensionOf(name);
        if (isImage(extension, mime)) {
            result.kind = "image";
            result.error = "图片文件请使用图片分析";
            return result;
        }
        try {
            if (isTextFile(extension, mime)) {
                result.kind = "text";
                boolean[] fileTruncated = new boolean[1];
                byte[] bytes = readPrefixFromUri(context, uri, MAX_TEXT_BYTES, fileTruncated);
                String text = decodeText(bytes);
                result.text = limitText(text, charLimit);
                result.truncated = fileTruncated[0] || text.length() > result.text.length();
                return result;
            }
            if ("pdf".equals(extension) || "application/pdf".equals(mime)) {
                result.kind = "pdf";
                extractPdf(context, uri, result, charLimit);
                return result;
            }
            if ("docx".equals(extension)) {
                result.kind = "docx";
                extractDocx(context, uri, result, charLimit);
                return result;
            }
            if ("xlsx".equals(extension)) {
                result.kind = "xlsx";
                extractXlsx(context, uri, result, charLimit);
                return result;
            }
            if ("pptx".equals(extension)) {
                result.kind = "pptx";
                extractPptx(context, uri, result, charLimit);
                return result;
            }
            if ("doc".equals(extension) || "xls".equals(extension) || "ppt".equals(extension)) {
                result.kind = extension;
                extractLegacyOffice(context, uri, result, charLimit);
                return result;
            }
            result.kind = "unsupported";
            result.error = "暂不支持这种文件类型";
            return result;
        } catch (Throwable error) {
            result.error = "读取失败：" + shortError(error);
            return result;
        }
    }

    private static void extractPdf(Context context, Uri uri, Result result, int charLimit) throws Exception {
        if (!pdfBoxReady) {
            PDFBoxResourceLoader.init(context.getApplicationContext());
            pdfBoxReady = true;
        }
        try (InputStream input = context.getContentResolver().openInputStream(uri)) {
            if (input == null) throw new IOException("无法打开文件");
            try (PDDocument document = PDDocument.load(input)) {
                int pages = document.getNumberOfPages();
                int end = Math.min(pages, MAX_PDF_PAGES);
                PDFTextStripper stripper = new PDFTextStripper();
                stripper.setStartPage(1);
                stripper.setEndPage(end);
                String text = stripper.getText(document);
                result.text = limitText(text, charLimit);
                result.truncated = pages > end || result.text.length() < text.length();
                if (result.text.trim().isEmpty()) {
                    result.error = "PDF 中没有可提取的文字（可能是扫描件）";
                } else if (pages > end) {
                    result.text += "\n\n（PDF 共 " + pages + " 页，只读取了前 " + end + " 页）";
                }
            }
        }
    }

    private static void extractDocx(Context context, Uri uri, Result result, int charLimit) throws Exception {
        Map<String, byte[]> entries = readZipEntries(context, uri, "word/document.xml", null, 1);
        byte[] xml = entries.get("word/document.xml");
        if (xml == null) throw new IOException("没有找到 Word 正文");
        StringBuilder out = new StringBuilder();
        parseWordRuns(xml, out, charLimit, MAX_DOCX_PARAGRAPHS);
        finishText(result, out, charLimit);
    }

    private static void extractPptx(Context context, Uri uri, Result result, int charLimit) throws Exception {
        Map<String, byte[]> entries = readZipEntries(context, uri, null, SLIDE_PATTERN, MAX_PPTX_SLIDES);
        List<Map.Entry<String, byte[]>> slides = new ArrayList<>(entries.entrySet());
        Collections.sort(slides, new Comparator<Map.Entry<String, byte[]>>() {
            @Override
            public int compare(Map.Entry<String, byte[]> a, Map.Entry<String, byte[]> b) {
                return Integer.compare(numberIn(a.getKey(), SLIDE_PATTERN), numberIn(b.getKey(), SLIDE_PATTERN));
            }
        });
        StringBuilder out = new StringBuilder();
        int page = 0;
        for (Map.Entry<String, byte[]> slide : slides) {
            page += 1;
            appendLimited(out, "【第 " + page + " 页】\n", charLimit);
            parseWordRuns(slide.getValue(), out, charLimit);
        }
        if (slides.isEmpty()) throw new IOException("没有找到幻灯片内容");
        finishText(result, out, charLimit);
    }

    private static void extractXlsx(Context context, Uri uri, Result result, int charLimit) throws Exception {
        Map<String, byte[]> entries = readZipEntries(context, uri, null, XLSX_PATTERN, MAX_XLSX_SHEETS + 1);
        List<String> shared = new ArrayList<>();
        byte[] strings = entries.get("xl/sharedStrings.xml");
        if (strings != null) parseSharedStrings(strings, shared);
        List<Map.Entry<String, byte[]>> sheets = new ArrayList<>(entries.entrySet());
        Collections.sort(sheets, new Comparator<Map.Entry<String, byte[]>>() {
            @Override
            public int compare(Map.Entry<String, byte[]> a, Map.Entry<String, byte[]> b) {
                return Integer.compare(numberIn(a.getKey(), SHEET_PATTERN), numberIn(b.getKey(), SHEET_PATTERN));
            }
        });
        StringBuilder out = new StringBuilder();
        int page = 0;
        for (Map.Entry<String, byte[]> sheet : sheets) {
            if (sheet.getKey().equals("xl/sharedStrings.xml")) continue;
            page += 1;
            appendLimited(out, "【工作表 " + page + "】\n", charLimit);
            parseSheet(sheet.getValue(), shared, out, charLimit);
        }
        if (page == 0) throw new IOException("没有找到工作表");
        finishText(result, out, charLimit);
    }

    private static void finishText(Result result, StringBuilder out, int charLimit) {
        String text = out.toString();
        result.text = limitText(text, charLimit);
        result.truncated = result.truncated || text.length() > result.text.length();
        if (result.text.trim().isEmpty()) result.error = "没有提取到可读文字";
    }

    private static Map<String, byte[]> readZipEntries(Context context, Uri uri, String singleName,
                                                      Pattern pattern, int maxEntries) throws IOException {
        Map<String, byte[]> entries = new LinkedHashMap<>();
        try (InputStream input = context.getContentResolver().openInputStream(uri)) {
            if (input == null) throw new IOException("无法打开文件");
            try (ZipInputStream zip = new ZipInputStream(input)) {
                ZipEntry entry;
                int count = 0;
                while ((entry = zip.getNextEntry()) != null) {
                    if (entry.isDirectory()) continue;
                    String name = entry.getName();
                    boolean wanted = singleName != null ? singleName.equals(name)
                            : pattern != null && pattern.matcher(name).matches();
                    if (!wanted) continue;
                    if (maxEntries > 0 && count >= maxEntries) continue;
                    byte[] data = readLimited(zip, MAX_ZIP_ENTRY_BYTES);
                    if (data == null) throw new IOException("文件内容过大，无法读取");
                    entries.put(name, data);
                    count += 1;
                }
            }
        }
        return entries;
    }

    private static void parseWordRuns(byte[] xml, StringBuilder out, int charLimit) throws Exception {
        parseWordRuns(xml, out, charLimit, 0);
    }

    private static void parseWordRuns(byte[] xml, StringBuilder out, int charLimit,
                                      int maxParagraphs) throws Exception {
        XmlPullParser parser = newParser(new ByteArrayInputStream(xml));
        int inText = 0;
        int paragraphs = 0;
        int event;
        while ((event = parser.next()) != XmlPullParser.END_DOCUMENT) {
            if (out.length() >= charLimit) return;
            if (event == XmlPullParser.START_TAG) {
                String local = localName(parser.getName());
                if ("t".equals(local)) {
                    inText += 1;
                } else if ("tab".equals(local)) {
                    appendLimited(out, "\t", charLimit);
                } else if ("br".equals(local) || "cr".equals(local)) {
                    appendLimited(out, "\n", charLimit);
                }
            } else if (event == XmlPullParser.TEXT) {
                if (inText > 0) appendLimited(out, parser.getText(), charLimit);
            } else if (event == XmlPullParser.END_TAG) {
                String local = localName(parser.getName());
                if ("t".equals(local) && inText > 0) {
                    inText -= 1;
                } else if ("p".equals(local)) {
                    appendLimited(out, "\n", charLimit);
                    paragraphs += 1;
                    if (maxParagraphs > 0 && paragraphs >= maxParagraphs) return;
                }
            }
        }
    }

    private static void parseSharedStrings(byte[] xml, List<String> out) throws Exception {
        XmlPullParser parser = newParser(new ByteArrayInputStream(xml));
        StringBuilder current = new StringBuilder();
        int inText = 0;
        int event;
        while ((event = parser.next()) != XmlPullParser.END_DOCUMENT) {
            if (event == XmlPullParser.START_TAG) {
                if ("t".equals(localName(parser.getName()))) inText += 1;
            } else if (event == XmlPullParser.TEXT) {
                if (inText > 0) current.append(parser.getText());
            } else if (event == XmlPullParser.END_TAG) {
                String local = localName(parser.getName());
                if ("t".equals(local) && inText > 0) inText -= 1;
                else if ("si".equals(local)) {
                    out.add(current.toString());
                    current.setLength(0);
                }
            }
        }
    }

    private static void parseSheet(byte[] xml, List<String> shared, StringBuilder out, int charLimit) throws Exception {
        XmlPullParser parser = newParser(new ByteArrayInputStream(xml));
        String cellRef = null;
        String cellType = null;
        StringBuilder cellValue = new StringBuilder();
        boolean inValue = false;
        boolean inText = false;
        TreeMap<Integer, String> row = new TreeMap<>();
        int rows = 0;
        int event;
        while ((event = parser.next()) != XmlPullParser.END_DOCUMENT) {
            if (out.length() >= charLimit) return;
            if (event == XmlPullParser.START_TAG) {
                String local = localName(parser.getName());
                if ("c".equals(local)) {
                    cellRef = attribute(parser, "r");
                    cellType = attribute(parser, "t");
                    cellValue.setLength(0);
                    inValue = false;
                    inText = false;
                } else if ("v".equals(local)) {
                    inValue = true;
                } else if ("t".equals(local)) {
                    inText = true;
                }
            } else if (event == XmlPullParser.TEXT) {
                if (inValue || inText) cellValue.append(parser.getText());
            } else if (event == XmlPullParser.END_TAG) {
                String local = localName(parser.getName());
                if ("v".equals(local)) {
                    inValue = false;
                } else if ("t".equals(local)) {
                    inText = false;
                } else if ("c".equals(local)) {
                    String value = cellValue.toString();
                    if ("s".equals(cellType)) {
                        try {
                            int index = Integer.parseInt(value.trim());
                            if (index >= 0 && index < shared.size()) value = shared.get(index);
                        } catch (Throwable ignored) {
                        }
                    }
                    int column = columnIndex(cellRef);
                    if (column < 0) column = row.size();
                    if (!value.isEmpty()) row.put(column, value);
                } else if ("row".equals(local)) {
                    rows += 1;
                    if (rows > MAX_XLSX_ROWS) { row.clear(); return; }
                    if (!row.isEmpty()) {
                        StringBuilder line = new StringBuilder();
                        int column = 0;
                        for (Map.Entry<Integer, String> item : row.entrySet()) {
                            while (column < item.getKey()) {
                                line.append('\t');
                                column += 1;
                            }
                            line.append(item.getValue());
                            column += 1;
                        }
                        appendLimited(out, line.toString() + "\n", charLimit);
                        row.clear();
                    }
                }
            }
        }
    }

    /**
     * Legacy .doc/.xls/.ppt have no Android Office COM. PC reads them through
     * Microsoft Office; here we recover their text runs locally from the OLE
     * container: Word/Excel/PowerPoint store most text as UTF-16LE (and older
     * files may also have printable 8-bit runs). This is best-effort text
     * extraction, not a layout renderer; formatting/tables are flattened.
     */
    private static void extractLegacyOffice(Context context, Uri uri, Result result, int charLimit)
            throws IOException {
        byte[] bytes;
        try (InputStream input = context.getContentResolver().openInputStream(uri)) {
            if (input == null) throw new IOException("无法打开文件");
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[64 * 1024];
            long total = 0;
            int read;
            while ((read = input.read(buffer)) != -1) {
                total += read;
                if (total > MAX_LEGACY_OFFICE_BYTES) {
                    throw new IOException("旧版 Office 文件不能超过 100 MB");
                }
                out.write(buffer, 0, read);
            }
            bytes = out.toByteArray();
        }
        StringBuilder out = new StringBuilder();
        java.util.HashSet<String> seen = new java.util.HashSet<>();
        // Unicode runs (UTF-16LE) carry Chinese Word/PPT/Excel text and most
        // modern English doc text inside the OLE streams.
        StringBuilder run = new StringBuilder();
        for (int i = 0; i + 1 < bytes.length && out.length() < charLimit; i += 2) {
            int low = bytes[i] & 0xff;
            int high = bytes[i + 1] & 0xff;
            char ch = (char) (low | (high << 8));
            if (isLegacyUnicodeChar(ch)) {
                run.append(ch);
            } else {
                appendLegacyRun(out, run, seen, charLimit);
            }
        }
        appendLegacyRun(out, run, seen, charLimit);
        // Some legacy files keep plain 8-bit strings. Only fill in when the
        // Unicode pass found little, to avoid duplicating normal documents.
        if (out.length() < 40) {
            java.io.ByteArrayOutputStream ascii = new java.io.ByteArrayOutputStream();
            for (int i = 0; i < bytes.length && out.length() < charLimit; i += 1) {
                int b = bytes[i] & 0xff;
                if ((b >= 0x20 && b <= 0x7e) || b == 9 || b == 10 || b == 13) {
                    ascii.write(b);
                } else {
                    if (ascii.size() > 0) {
                        appendLegacyRun(out, new StringBuilder(ascii.toString("ISO-8859-1")),
                                seen, charLimit);
                        ascii.reset();
                    }
                }
            }
            if (ascii.size() > 0) {
                appendLegacyRun(out, new StringBuilder(ascii.toString("ISO-8859-1")),
                        seen, charLimit);
            }
        }
        result.text = limitText(out.toString(), charLimit);
        result.truncated = out.length() >= charLimit;
        if (result.text.trim().isEmpty()) {
            result.error = "旧版 Office 文件里没有提取到可读文字";
        }
    }

    private static boolean isLegacyUnicodeChar(char ch) {
        if (ch == '\n' || ch == '\r' || ch == '\t' || ch == ' ') return true;
        if (ch >= 0x21 && ch <= 0x7e) return true;
        return (ch >= 0x3000 && ch <= 0x303f)   // CJK punctuation
                || (ch >= 0x4e00 && ch <= 0x9fff) // CJK unified ideographs
                || (ch >= 0xff00 && ch <= 0xffef) // full-width punctuation / latin
                || (ch >= 0x2010 && ch <= 0x2027); // dashes, quotes, ellipsis
    }

    private static void appendLegacyRun(StringBuilder out, StringBuilder run,
                                        java.util.HashSet<String> seen, int charLimit) {
        if (out.length() >= charLimit) {
            run.setLength(0);
            return;
        }
        if (run.length() >= 2) {
            String value = run.toString().replace('\r', '\n').trim();
            boolean useful = value.length() >= 4;
            if (!useful) {
                for (int i = 0; i < value.length(); i += 1) {
                    char c = value.charAt(i);
                    if (c >= 0x3000) { useful = true; break; }
                }
            }
            if (useful && !seen.contains(value)) {
                seen.add(value);
                String text = value.replaceAll("\\n{3,}", "\n\n");
                appendLimited(out, text + "\n", charLimit);
            }
        }
        run.setLength(0);
    }

    private static XmlPullParser newParser(InputStream input) throws Exception {
        XmlPullParserFactory factory = XmlPullParserFactory.newInstance();
        factory.setNamespaceAware(true);
        XmlPullParser parser = factory.newPullParser();
        parser.setInput(input, "UTF-8");
        return parser;
    }

    private static String attribute(XmlPullParser parser, String wanted) {
        for (int i = 0; i < parser.getAttributeCount(); i += 1) {
            if (wanted.equals(localName(parser.getAttributeName(i)))) {
                return parser.getAttributeValue(i);
            }
        }
        return null;
    }

    private static String localName(String name) {
        if (name == null) return "";
        int colon = name.indexOf(':');
        return colon >= 0 ? name.substring(colon + 1) : name;
    }

    private static int columnIndex(String ref) {
        if (ref == null) return -1;
        int value = 0;
        boolean found = false;
        for (int i = 0; i < ref.length(); i += 1) {
            char ch = Character.toUpperCase(ref.charAt(i));
            if (ch < 'A' || ch > 'Z') break;
            value = value * 26 + (ch - 'A' + 1);
            found = true;
        }
        return found ? value - 1 : -1;
    }

    private static void appendLimited(StringBuilder out, String text, int limit) {
        if (text == null || text.isEmpty() || out.length() >= limit) return;
        int room = limit - out.length();
        if (text.length() > room) out.append(text, 0, room);
        else out.append(text);
    }

    private static String limitText(String text, int charLimit) {
        if (text == null) return "";
        if (text.length() <= charLimit) return text;
        return text.substring(0, charLimit);
    }

    private static byte[] readLimited(InputStream input, int maxBytes) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        int read;
        while ((read = input.read(buffer)) != -1) {
            if (out.size() + read > maxBytes) {
                int room = maxBytes - out.size();
                if (room > 0) out.write(buffer, 0, room);
                return null;
            }
            out.write(buffer, 0, read);
        }
        return out.toByteArray();
    }

    private static byte[] readPrefixFromUri(Context context, Uri uri, int maxBytes,
                                            boolean[] truncated) throws IOException {
        try (InputStream input = context.getContentResolver().openInputStream(uri)) {
            if (input == null) throw new IOException("无法打开文件");
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) != -1) {
                if (out.size() + read > maxBytes) {
                    int room = maxBytes - out.size();
                    if (room > 0) out.write(buffer, 0, room);
                    truncated[0] = true;
                    break;
                }
                out.write(buffer, 0, read);
            }
            return out.toByteArray();
        }
    }

    private static String decodeText(byte[] bytes) {
        String text = tryDecode(bytes, StandardCharsets.UTF_8);
        if (text == null) {
            try {
                text = new String(bytes, java.nio.charset.Charset.forName("GB18030"));
            } catch (Throwable ignored) {
                text = new String(bytes, StandardCharsets.UTF_8);
            }
        }
        if (text != null && text.startsWith("\uFEFF")) text = text.substring(1);
        return text == null ? "" : text.replace("\u0000", "");
    }

    private static String tryDecode(byte[] bytes, java.nio.charset.Charset charset) {
        try {
            CharsetDecoder decoder = charset.newDecoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT);
            return decoder.decode(ByteBuffer.wrap(bytes)).toString();
        } catch (Throwable ignored) {
            return null;
        }
    }

    private static int numberIn(String name, Pattern pattern) {
        Matcher matcher = pattern.matcher(name);
        if (matcher.matches()) {
            try {
                return Integer.parseInt(matcher.group(1));
            } catch (Throwable ignored) {
            }
        }
        return 0;
    }

    private static String extensionOf(String name) {
        String value = String.valueOf(name == null ? "" : name);
        int dot = value.lastIndexOf('.');
        return dot >= 0 ? value.substring(dot + 1).toLowerCase() : "";
    }

    private static boolean isImage(String extension, String mime) {
        if (mime != null && mime.toLowerCase().startsWith("image/")) return true;
        return "png".equals(extension) || "jpg".equals(extension) || "jpeg".equals(extension)
                || "webp".equals(extension) || "gif".equals(extension) || "bmp".equals(extension)
                || "heic".equals(extension) || "heif".equals(extension);
    }

    private static boolean isTextFile(String extension, String mime) {
        if (mime != null && (mime.toLowerCase().startsWith("text/")
                || "application/json".equalsIgnoreCase(mime)
                || "application/xml".equalsIgnoreCase(mime))) {
            return true;
        }
        switch (extension) {
            case "txt":
            case "md":
            case "markdown":
            case "log":
            case "csv":
            case "tsv":
            case "json":
            case "xml":
            case "html":
            case "htm":
            case "yaml":
            case "yml":
            case "ini":
            case "conf":
            case "cfg":
            case "java":
            case "kt":
            case "kts":
            case "js":
            case "mjs":
            case "ts":
            case "css":
            case "py":
            case "c":
            case "cpp":
            case "cc":
            case "h":
            case "hpp":
            case "sql":
            case "sh":
            case "bat":
            case "ps1":
            case "gradle":
            case "srt":
            case "vtt":
                return true;
            default:
                return false;
        }
    }

    private static String shortError(Throwable error) {
        String message = error == null ? null : error.getMessage();
        if (message == null || message.trim().isEmpty()) {
            return error == null ? "未知错误" : error.getClass().getSimpleName();
        }
        return message.length() > 160 ? message.substring(0, 160) + "…" : message;
    }
}
