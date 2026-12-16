import java.nio.charset.Charset;
import java.util.Locale;
import java.util.stream.Collectors;

class EnsWrightPortabilityFixture {
    public static void main(String[] args) {
        System.out.println(Locale.getDefault().toLanguageTag());
        System.out.println("acacia_boat".toUpperCase().codePoints()
            .mapToObj(Integer::toHexString).collect(Collectors.joining(",")));
        System.out.println(Charset.defaultCharset().name());
        System.out.println("İstanbul ışık çığ öçşüğ ✓");
        System.err.println("Türkçe stderr: ıİşŞğĞ");
    }
}
