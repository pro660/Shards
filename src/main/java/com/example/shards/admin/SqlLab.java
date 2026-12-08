package com.example.shards.admin;

import java.sql.DriverManager;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;
import java.util.concurrent.Semaphore;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;

@Component
final class SqlLab {

    private static final int MAX_ROWS = 100;
    private static final int MAX_RESULTS = 8;
    private static final int MAX_COLUMNS = 40;
    private static final int MAX_CELL_LENGTH = 500;
    private static final int MAX_DISPLAY_CHARACTERS = 160_000;
    private static final String CONSOLE_USER = "shards_sql_console";

    private final Semaphore sessions = new Semaphore(2);
    private final String url;
    private final String password;
    private final String directPassword;

    SqlLab(@Value("${SQL_LAB_PORT:15436}") int port, @Value("${SQL_LAB_PASSWORD:}") String password,
           @Value("${SQL_CONSOLE_PASSWORD:}") String directPassword) {
        this.url = "jdbc:postgresql://127.0.0.1:" + port + "/sql_lab";
        this.password = password;
        this.directPassword = directPassword;
    }

    SqlConsoleController.Result execute(String script) {
        return execute(url, "sql_terminal", password, script,
                "Start SQL Lab with scripts/Start-SqlLab.ps1, then restart Spring Boot.");
    }

    SqlConsoleController.Result executeOnDatabase(String jdbcUrl, String script) {
        return execute(jdbcUrl, CONSOLE_USER, directPassword, script,
                "Set up direct SQL access with scripts/Enable-DirectSql.ps1, then restart Spring Boot.");
    }

    private SqlConsoleController.Result execute(String jdbcUrl, String user, String credential, String script,
                                                String setupMessage) {
        if (script == null || script.isBlank() || script.length() > 16_000) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Enter up to 16,000 characters of PostgreSQL SQL.");
        }
        if (credential.isBlank()) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, setupMessage);
        }
        if (!sessions.tryAcquire()) {
            throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS, "The SQL console is busy.");
        }
        // Native SQL uses a new connection with a dedicated role. Application pool credentials
        // are never reused, and session changes cannot leak across console requests.
        Properties options = new Properties();
        options.setProperty("user", user);
        options.setProperty("password", credential);
        options.setProperty("connectTimeout", "3");
        options.setProperty("socketTimeout", "6");
        options.setProperty("maxResultBuffer", "2M");
        options.setProperty("preferQueryMode", "simple");
        options.setProperty("logServerErrorDetail", "false");
        try (var connection = DriverManager.getConnection(jdbcUrl, options);
             var statement = connection.createStatement()) {
            statement.setQueryTimeout(4);
            statement.setMaxRows(MAX_ROWS + 1);
            statement.setEscapeProcessing(false);
            verifyConsoleRole(statement, user);
            return collect(statement, statement.execute(script));
        } catch (SQLException failure) {
            String state = failure.getSQLState();
            if (state == null || state.startsWith("08") || state.startsWith("28")) {
                throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE,
                        "Could not connect to the selected database as the SQL console role.");
            }
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST,
                    "PostgreSQL " + state + " · " + abbreviate(failure.getMessage(), 500));
        } finally {
            sessions.release();
        }
    }

    private static void verifyConsoleRole(Statement statement, String expectedRole) throws SQLException {
        try (var role = statement.executeQuery("""
                SELECT current_user, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls
                FROM pg_catalog.pg_roles WHERE rolname = session_user AND current_user = session_user
                """)) {
            if (!role.next() || !expectedRole.equals(role.getString(1)) || role.getBoolean(2) || role.getBoolean(3)
                    || role.getBoolean(4) || role.getBoolean(5) || role.getBoolean(6)) {
                throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE,
                        "The database did not authenticate the expected limited SQL console role.");
            }
        }
    }

    private static SqlConsoleController.Result collect(Statement statement, boolean hasRows) throws SQLException {
        List<SqlConsoleController.Output> results = new ArrayList<>();
        int remaining = MAX_DISPLAY_CHARACTERS;
        while (hasRows || statement.getUpdateCount() != -1) {
            if (results.size() == MAX_RESULTS || remaining <= 0) {
                return new SqlConsoleController.Result(results, true);
            }
            if (hasRows) {
                try (ResultSet rows = statement.getResultSet()) {
                    var schema = rows.getMetaData();
                    int width = Math.min(schema.getColumnCount(), MAX_COLUMNS);
                    List<String> columns = new ArrayList<>(width);
                    for (int column = 1; column <= width; column++) {
                        columns.add(schema.getColumnLabel(column));
                    }
                    var values = new ArrayList<List<String>>();
                    while (values.size() < MAX_ROWS && remaining > 0 && rows.next()) {
                        var row = new ArrayList<String>(width);
                        for (int column = 1; column <= width; column++) {
                            String value = abbreviate(rows.getString(column), MAX_CELL_LENGTH);
                            row.add(value);
                            remaining -= value == null ? 8 : value.length() + 8;
                        }
                        values.add(row);
                    }
                    results.add(new SqlConsoleController.Output(columns, values, null,
                            remaining <= 0 || rows.next() || schema.getColumnCount() > width));
                }
            } else {
                results.add(new SqlConsoleController.Output(List.of(), List.of(), statement.getUpdateCount(), false));
            }
            hasRows = statement.getMoreResults();
        }
        return new SqlConsoleController.Result(results, false);
    }

    private static String abbreviate(String value, int maxLength) {
        return value == null || value.length() <= maxLength ? value : value.substring(0, maxLength - 1) + "…";
    }
}
