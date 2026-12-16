package dev.ensisdev.enswright.example;

import java.math.BigInteger;
import java.util.Random;

public class BehaviorCheck {
    public static void main(String[] args) {
        long[] boundaries = {-100, -1, 0, 1, 2, 3, 100, 10000};
        for (long value : boundaries) check(value);
        Random random = new Random(42);
        for (int i = 0; i < 1000; i++) check(random.nextInt(10001));
        System.out.println("1008 independent arithmetic checks passed");
    }
    private static void check(long size) {
        long expected = size <= 0 ? 0 : BigInteger.valueOf(size).multiply(BigInteger.valueOf(size - 1)).divide(BigInteger.TWO).longValue();
        long actual = Calculator.calculate(size);
        if (actual != expected) throw new AssertionError("Input " + size + ": " + actual + " != " + expected);
    }
}
