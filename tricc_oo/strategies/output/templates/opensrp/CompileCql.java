import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.cqframework.cql.cql2elm.CqlCompilerException;
import org.cqframework.cql.cql2elm.CqlCompilerOptions;
import org.cqframework.cql.cql2elm.CqlTranslator;
import org.cqframework.cql.cql2elm.DefaultLibrarySourceProvider;
import org.cqframework.cql.cql2elm.LibraryBuilder;
import org.cqframework.cql.cql2elm.LibraryManager;
import org.cqframework.cql.cql2elm.LibrarySourceProvider;
import org.cqframework.cql.cql2elm.ModelManager;
import org.cqframework.cql.elm.tracking.TrackBack;
import org.hl7.elm.r1.VersionedIdentifier;

/**
 * Compile every {@code *.cql} of a TRICC OpenSRP package {@code library/} folder to ELM JSON.
 *
 * <p>The options are those of the app's CQL engine (android-fhir FhirOperator with
 * {@code EvaluationSettings.getDefault()}, i.e. cqf-fhir-cql 3.8 {@code CqlOptions.defaultOptions()}):
 * {@code CqlCompilerOptions.defaultOptions()} (EnableAnnotations, EnableLocators,
 * DisableListDemotion, DisableListPromotion) with {@code SignatureLevel.All}, compatibility level
 * 1.5 and error level Info. The engine compares the options recorded in the ELM translator
 * annotation with its own and recompiles the CQL when they differ, so they must match exactly.
 *
 * <p>A {@link LibraryManager} whose source provider is the {@code library/} folder resolves
 * includes between the package libraries (the Helper). Files are matched by their
 * {@code library "<name>"} declaration, since TRICC names them {@code <name>.cql} with hyphens
 * that {@link DefaultLibrarySourceProvider} would read as a version.
 *
 * <p>Usage: {@code java CompileCql <library dir> <out dir> [options]}, where options is a comma
 * list of {@code CqlCompilerOptions.Options} names and {@code signatureLevel=},
 * {@code compatibilityLevel=}, {@code errorLevel=} settings; it replaces the default set.
 *
 * <p>Writes {@code <out dir>/<cql file stem>.elm.json}. Exit 0 when every library translates,
 * 1 when one has errors (the messages go to stderr), 2 on bad arguments.
 */
public final class CompileCql {
  /** The app engine's options; FHIR_CQL_OPTIONS replaces them as a whole. */
  static final String DEFAULT_OPTIONS =
      "EnableAnnotations,EnableLocators,DisableListDemotion,DisableListPromotion,"
          + "signatureLevel=All,compatibilityLevel=1.5,errorLevel=Info";

  public static void main(String[] args) throws Exception {
    if (args.length < 2 || "-h".equals(args[0]) || "--help".equals(args[0])) {
      System.err.println("Usage: CompileCql <library dir> <out dir> [options]");
      System.err.println("  options default: " + DEFAULT_OPTIONS);
      System.exit(args.length < 2 ? 2 : 0);
    }
    Path libDir = Path.of(args[0]).toAbsolutePath();
    Path outDir = Path.of(args[1]).toAbsolutePath();
    String spec = args.length >= 3 && !args[2].isBlank() ? args[2] : DEFAULT_OPTIONS;
    if (!Files.isDirectory(libDir)) {
      System.err.println("ERROR: not a directory: " + libDir);
      System.exit(2);
    }
    CqlCompilerOptions options;
    try {
      options = parseOptions(spec);
    } catch (IllegalArgumentException e) {
      System.err.println("ERROR: bad CQL options '" + spec + "': " + e.getMessage());
      System.exit(2);
      return;
    }
    Files.createDirectories(outDir);

    List<Path> sources = new ArrayList<>();
    try (DirectoryStream<Path> ds = Files.newDirectoryStream(libDir, "*.cql")) {
      for (Path p : ds) {
        sources.add(p);
      }
    }
    sources.sort(null);
    if (sources.isEmpty()) {
      System.err.println("no .cql under " + libDir);
      return;
    }

    ModelManager modelManager = new ModelManager();
    LibraryManager libraryManager = new LibraryManager(modelManager, options);
    libraryManager.getLibrarySourceLoader().registerProvider(new PackageLibrarySourceProvider(sources));
    libraryManager.getLibrarySourceLoader().registerProvider(new DefaultLibrarySourceProvider(libDir));

    System.err.println("CQL options: " + spec);
    int failed = 0;
    for (Path src : sources) {
      String file = src.getFileName().toString();
      String stem = file.substring(0, file.length() - ".cql".length());
      CqlTranslator translator = CqlTranslator.fromFile(new File(src.toString()), libraryManager);
      List<CqlCompilerException> errors = translator.getErrors();
      if (!errors.isEmpty()) {
        failed++;
        System.err.println("E_CQL_COMPILE " + file + ": " + errors.size() + " error(s)");
        for (CqlCompilerException e : errors) {
          System.err.println("  " + file + where(e) + " " + e.getMessage());
        }
        continue;
      }
      Path out = outDir.resolve(stem + ".elm.json");
      Files.writeString(out, translator.toJson(), StandardCharsets.UTF_8);
      System.err.println(
          "compiled " + file + " -> " + out.getFileName() + " (" + translator.getWarnings().size()
              + " warning(s))");
      for (CqlCompilerException w : translator.getWarnings()) {
        System.err.println("  warning " + file + where(w) + " " + w.getMessage());
      }
    }
    if (failed > 0) {
      System.err.println("E_CQL_COMPILE: " + failed + " of " + sources.size() + " libraries did not translate");
      System.exit(1);
    }
  }

  /** Parse the comma list into compiler options; unknown names are an error. */
  static CqlCompilerOptions parseOptions(String spec) {
    Set<CqlCompilerOptions.Options> flags = EnumSet.noneOf(CqlCompilerOptions.Options.class);
    LibraryBuilder.SignatureLevel signatureLevel = LibraryBuilder.SignatureLevel.None;
    String compatibilityLevel = "1.5";
    CqlCompilerException.ErrorSeverity errorLevel = CqlCompilerException.ErrorSeverity.Info;
    for (String raw : spec.split(",")) {
      String item = raw.trim();
      if (item.isEmpty()) {
        continue;
      }
      int eq = item.indexOf('=');
      if (eq < 0) {
        flags.add(CqlCompilerOptions.Options.valueOf(item));
        continue;
      }
      String key = item.substring(0, eq).trim().toLowerCase(Locale.ROOT);
      String value = item.substring(eq + 1).trim();
      switch (key) {
        case "signaturelevel":
          signatureLevel = LibraryBuilder.SignatureLevel.valueOf(value);
          break;
        case "compatibilitylevel":
          compatibilityLevel = value;
          break;
        case "errorlevel":
          errorLevel = CqlCompilerException.ErrorSeverity.valueOf(value);
          break;
        default:
          throw new IllegalArgumentException("unknown setting " + key);
      }
    }
    CqlCompilerOptions options =
        new CqlCompilerOptions(
            errorLevel, signatureLevel, flags.toArray(new CqlCompilerOptions.Options[0]));
    options.setCompatibilityLevel(compatibilityLevel);
    return options;
  }

  private static String where(CqlCompilerException e) {
    TrackBack tb = e.getLocator();
    return tb == null ? "" : ":" + tb.getStartLine() + ":" + tb.getStartChar();
  }

  /** Serves the package's .cql files by the library name (and version) they declare. */
  static final class PackageLibrarySourceProvider implements LibrarySourceProvider {
    private static final Pattern DECLARATION =
        Pattern.compile(
            "^\\s*library\\s+(?:\"([^\"]+)\"|([A-Za-z_][A-Za-z0-9_]*))(?:\\s+version\\s+'([^']*)')?",
            Pattern.MULTILINE);
    private final Map<String, Path> byName = new HashMap<>();
    private final Map<String, String> versions = new HashMap<>();

    PackageLibrarySourceProvider(List<Path> sources) throws IOException {
      for (Path src : sources) {
        Matcher m = DECLARATION.matcher(Files.readString(src, StandardCharsets.UTF_8));
        if (m.find()) {
          String name = m.group(1) != null ? m.group(1) : m.group(2);
          byName.putIfAbsent(name, src);
          versions.putIfAbsent(name, m.group(3));
        }
      }
    }

    @Override
    public InputStream getLibrarySource(VersionedIdentifier id) {
      Path src = byName.get(id.getId());
      if (src == null) {
        return null;
      }
      String declared = versions.get(id.getId());
      if (id.getVersion() != null && declared != null && !id.getVersion().equals(declared)) {
        return null;
      }
      try {
        return new ByteArrayInputStream(Files.readAllBytes(src));
      } catch (IOException e) {
        throw new IllegalStateException("cannot read " + src, e);
      }
    }
  }

  private CompileCql() {}
}
