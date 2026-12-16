package dev.ensisdev.enswright.benchmark;
public class SampleTarget {
    public static long calculate(long size) {
        long total = 0;
        for (long i = 0; i < size; i++) total += i;
        return total;
    }
}
