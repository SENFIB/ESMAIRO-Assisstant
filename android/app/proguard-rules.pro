# Vosk/JNA native entry points and Chaquopy reflection must remain named.
-keep class org.vosk.** { *; }
-keep class com.sun.jna.** { *; }
-keep class com.chaquo.python.** { *; }
-keep class com.esmairo.assistant.** { *; }
-dontwarn com.sun.jna.**
