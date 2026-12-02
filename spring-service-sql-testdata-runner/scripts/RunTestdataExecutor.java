// Java execution engine for spring-service-sql-testdata-runner (fallback when python-oracledb is unavailable).
//
// Launched by run_testdata.py only:
//   java -cp ojdbc11.jar RunTestdataExecutor.java <plan.txt> <result.json>
//
// plan.txt (UTF-8, tab separated, strings base64):
//   CONN  <url> <user> <schema|empty> <maxRows>
//   FILE  <tx|each> <name>
//   STMT  <index> <sql>
// The password is read from env TESTDATA_RUNNER_INTERNAL_PASSWORD (never written to disk).
//
// Semantics are identical to the Python engine:
//   tx   : one transaction per file; first error -> rollback, rest SKIPPED, later files SKIPPED
//   each : statement by statement, continue on error, rollback at the end (read-only)

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.*;
import java.time.format.DateTimeFormatter;
import java.util.*;

public class RunTestdataExecutor {

    record Stmt(int index, String sql) {}
    record FilePlan(String name, String mode, List<Stmt> stmts) {}

    static final DateTimeFormatter ISO = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss");

    public static void main(String[] args) throws Exception {
        List<String> lines = Files.readAllLines(Path.of(args[0]), StandardCharsets.UTF_8);
        Path out = Path.of(args[1]);
        String url = null, user = null, schema = null;
        int maxRows = 50;
        List<FilePlan> files = new ArrayList<>();
        for (String line : lines) {
            if (line.isBlank()) continue;
            String[] p = line.split("\t", -1);
            switch (p[0]) {
                case "CONN" -> { url = d(p[1]); user = d(p[2]); schema = d(p[3]); maxRows = Integer.parseInt(p[4]); }
                case "FILE" -> files.add(new FilePlan(d(p[2]), p[1], new ArrayList<>()));
                case "STMT" -> files.get(files.size() - 1).stmts().add(new Stmt(Integer.parseInt(p[1]), d(p[2])));
                default -> throw new IllegalArgumentException("bad plan line: " + p[0]);
            }
        }

        StringBuilder sb = new StringBuilder();
        sb.append("{\"javaVersion\":").append(q(System.getProperty("java.version")));
        Connection c;
        try {
            c = DriverManager.getConnection(url, user, System.getenv("TESTDATA_RUNNER_INTERNAL_PASSWORD"));
        } catch (SQLException e) {
            sb.append(",\"connect_error\":").append(q(e.getMessage())).append(",\"files\":[]}");
            Files.writeString(out, sb.toString(), StandardCharsets.UTF_8);
            return;
        }
        try (c) {
            c.setAutoCommit(false);
            sb.append(",\"db_version\":").append(q(c.getMetaData().getDatabaseProductVersion().split("\n")[0]));
            if (schema != null && !schema.isEmpty()) {
                try (Statement s = c.createStatement()) {
                    s.execute("ALTER SESSION SET CURRENT_SCHEMA = " + schema);
                }
            }
            sb.append(",\"connect_error\":null,\"files\":[");
            boolean aborted = false;
            for (int fi = 0; fi < files.size(); fi++) {
                FilePlan f = files.get(fi);
                if (fi > 0) sb.append(',');
                sb.append("{\"name\":").append(q(f.name()));
                StringBuilder ss = new StringBuilder();
                String status;
                if (aborted) {
                    for (int i = 0; i < f.stmts().size(); i++) {
                        if (i > 0) ss.append(',');
                        ss.append("{\"index\":").append(f.stmts().get(i).index()).append(",\"status\":\"SKIPPED\"}");
                    }
                    status = "SKIPPED";
                } else {
                    boolean failed = false;
                    boolean tx = f.mode().equals("tx");
                    for (int i = 0; i < f.stmts().size(); i++) {
                        Stmt st = f.stmts().get(i);
                        if (i > 0) ss.append(',');
                        ss.append("{\"index\":").append(st.index());
                        if (failed && tx) { ss.append(",\"status\":\"SKIPPED\"}"); continue; }
                        long t0 = System.nanoTime();
                        try (Statement s = c.createStatement()) {
                            boolean hasRs = s.execute(st.sql());
                            if (hasRs) {
                                try (ResultSet rs = s.getResultSet()) {
                                    ResultSetMetaData md = rs.getMetaData();
                                    int n = md.getColumnCount();
                                    ss.append(",\"columns\":[");
                                    for (int k = 1; k <= n; k++) { if (k > 1) ss.append(','); ss.append(q(md.getColumnLabel(k))); }
                                    ss.append("],\"rows\":[");
                                    int total = 0;
                                    while (rs.next()) {
                                        total++;
                                        if (total <= maxRows) {
                                            if (total > 1) ss.append(',');
                                            ss.append('[');
                                            for (int k = 1; k <= n; k++) { if (k > 1) ss.append(','); ss.append(q(fmt(rs, k, md.getColumnType(k)))); }
                                            ss.append(']');
                                        }
                                    }
                                    ss.append("],\"total_rows\":").append(total).append(",\"rowcount\":").append(total);
                                }
                            } else {
                                ss.append(",\"rowcount\":").append(s.getUpdateCount());
                            }
                            ss.append(",\"status\":\"OK\"");
                        } catch (SQLException e) {
                            failed = true;
                            ss.append(",\"status\":\"ERROR\",\"error\":").append(q(e.getMessage() == null ? e.toString() : e.getMessage().trim()));
                        }
                        double ms = Math.round((System.nanoTime() - t0) / 100_000.0) / 10.0;
                        ss.append(",\"elapsed_ms\":").append(ms).append('}');
                    }
                    if (tx) {
                        if (failed) { c.rollback(); status = "ROLLED_BACK"; aborted = true; }
                        else { c.commit(); status = "COMMITTED"; }
                    } else {
                        c.rollback();
                        status = failed ? "DONE_WITH_ERRORS" : "DONE";
                    }
                }
                sb.append(",\"status\":").append(q(status)).append(",\"statements\":[").append(ss).append("]}");
            }
            sb.append("]}");
            try { c.rollback(); } catch (SQLException ignored) {}
        }
        Files.writeString(out, sb.toString(), StandardCharsets.UTF_8);
    }

    static String fmt(ResultSet rs, int k, int type) throws SQLException {
        switch (type) {
            case Types.DATE, Types.TIMESTAMP, Types.TIMESTAMP_WITH_TIMEZONE -> {
                Timestamp ts = rs.getTimestamp(k);
                if (ts == null) return null;
                String s = ts.toLocalDateTime().format(ISO);
                int micros = ts.getNanos() / 1000;
                return micros != 0 ? s + String.format(".%06d", micros) : s;
            }
            case Types.NUMERIC, Types.DECIMAL, Types.INTEGER, Types.BIGINT, Types.SMALLINT, Types.TINYINT -> {
                BigDecimal bd = rs.getBigDecimal(k);
                if (bd == null) return null;
                bd = bd.stripTrailingZeros();
                return bd.scale() < 0 ? bd.setScale(0).toPlainString() : bd.toPlainString();
            }
            case Types.CLOB, Types.NCLOB -> {
                Clob cl = rs.getClob(k);
                if (cl == null) return null;
                long len = cl.length();
                return cl.getSubString(1, (int) Math.min(len, 1000));
            }
            case Types.BLOB, Types.BINARY, Types.VARBINARY, Types.LONGVARBINARY -> {
                byte[] b = rs.getBytes(k);
                return b == null ? null : "<BINARY " + b.length + " bytes>";
            }
            default -> {
                String s = rs.getString(k);
                return s == null ? null : (s.length() > 1000 ? s.substring(0, 1000) : s);
            }
        }
    }

    static String d(String b64) {
        return b64 == null || b64.isEmpty() ? "" : new String(Base64.getDecoder().decode(b64), StandardCharsets.UTF_8);
    }

    static String q(String s) {
        if (s == null) return "null";
        StringBuilder b = new StringBuilder("\"");
        for (char ch : s.toCharArray()) {
            switch (ch) {
                case '"' -> b.append("\\\"");
                case '\\' -> b.append("\\\\");
                case '\n' -> b.append("\\n");
                case '\r' -> b.append("\\r");
                case '\t' -> b.append("\\t");
                default -> { if (ch < 0x20) b.append(String.format("\\u%04x", (int) ch)); else b.append(ch); }
            }
        }
        return b.append('"').toString();
    }
}
